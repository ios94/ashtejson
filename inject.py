import glob
import os
import plistlib
import shutil
import zipfile
import lief

ALERT_DYLIB = "AlertAshte.dylib"

EXTRA_DYLIB_ENV_MAP = [
    ("libashte.dylib", "DYLIB_LIBASHTE"),
    ("libsubstrete.dylib", "DYLIB_LIBSUBSTRETE"),
    ("IGCashte.dylib", "DYLIB_IGCASHTE"),
    ("libsubstrate.dylib", "DYLIB_LIBSUBSTRATE"),
]


def inject_library(binary_path: str, load_path: str) -> bool:
    if not os.path.isfile(binary_path) or os.path.islink(binary_path):
        return False
    parsed = lief.MachO.parse(binary_path)
    if not parsed:
        return False

    changed = False
    for arch in parsed:
        existing = {lib.name for lib in arch.libraries}
        if load_path not in existing:
            arch.add_library(load_path)
            changed = True

    if changed:
        parsed.write(binary_path)
        os.chmod(binary_path, 0o755)
    return changed


def zip_directory_preserve_mode(src_dir: str, out_zip: str) -> None:
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(src_dir):
            for name in files:
                full_path = os.path.join(root, name)
                rel_path = os.path.relpath(full_path, src_dir).replace("\\", "/")
                info = zipfile.ZipInfo(rel_path)
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = os.stat(full_path).st_mode & 0o777
                info.external_attr = (0o100000 | mode) << 16
                with open(full_path, "rb") as f:
                    zf.writestr(info, f.read())


def inject() -> None:
    alert_yes = os.environ.get("DYLIB_ALERTASHTE", "No").strip().lower() == "yes"

    selected_dylibs = []
    if alert_yes:
        # Ø¦ÛÚ¯ÛØ± Ø¦ÛÙÛÛ Ø³ÛØ±ÛÙÛ (AlertAshte.dylib) Yes Ø¨ÛØªØ ÙÛØ± Ù¥ Ø¯Ø§ÛÙÛØ¨ÛÚ©Û Ù¾ÛÚ©ÛÙÛ Ø¯ÛÚÙÛ ÙØ§Ù ÛØ§Ø±Û (ØªÛÙØ§ÙÛØª Ø¦ÛÚ¯ÛØ± Ø¦ÛÙØ§ÙÛ ØªØ± No Ø¨Ù)
        for dylib_name in [ALERT_DYLIB] + [d for d, _ in EXTRA_DYLIB_ENV_MAP]:
            if os.path.isfile(dylib_name) and dylib_name not in selected_dylibs:
                selected_dylibs.append(dylib_name)
    else:
        # Ø¦ÛÚ¯ÛØ± Ø¦ÛÙÛÛ Ø³ÛØ±ÛÙÛ No Ø¨ÛØªØ ØªÛÙÙØ§ Ø¦ÛÙØ§ÙÛÛ Ø®ÙØ§Ø±ÛÙÛ Ú©Û Yes Ú©Ø±Ø§ÙÙ Ø¯ÛÚÙÛ ÙØ§Ù ÛØ§Ø±Û (Ù¡ Ø¯Ø§ÙÛØ Ù¢ Ø¯Ø§ÙÛØ ÛØ§Ù ÙÛØ± ÚÛÙØ¯ÛÚ©)
        for dylib_name, env_key in EXTRA_DYLIB_ENV_MAP:
            if os.environ.get(env_key, "No").strip().lower() == "yes" and os.path.isfile(dylib_name):
                selected_dylibs.append(dylib_name)

    if not selected_dylibs:
        print("ÙÛÚ Ø¯Ø§ÛÙÛØ¨ÛÚ© ÙÛÚµÙÛØ¨ÚÛØ±Ø¯Ø±Ø§ÙÛ (Yes) ÛØ§Ù ÙÛ ÙÛÚµØ¯ÛØ±Û Ø³ÛØ±ÛÚ©ÛØ¯Ø§ ÙÛØ¯ÛØ²Ø±Ø§ÛÛÙÛ!")
        return

    ipa_list = sorted(glob.glob("ipas/*.ipa"))
    if not ipa_list:
        print("ÙÛÚ ÙØ§ÛÙÛÚ©Û IPA ÙÛØ¯ÛØ²Ø±Ø§ÛÛÙÛ!")
        return

    print(f"Ø¯Ø§ÛÙÛØ¨ÛÚ©Ø§Ù Ø¨Û inject: {', '.join(selected_dylibs)}")
    work_dir = "extracted_ipa"

    for target_ipa in ipa_list:
        print(f"\nØ¯ÛØ³ØªÙ¾ÛÚ©Ø±Ø¯ÙÛ Ú©Ø§Ø± ÙÛØ³ÛØ±: {target_ipa}")
        if os.path.exists(work_dir):
            shutil.rmtree(work_dir)
        os.makedirs(work_dir, exist_ok=True)

        with zipfile.ZipFile(target_ipa, "r") as zip_ref:
            zip_ref.extractall(work_dir)

        payload_dir = os.path.join(work_dir, "Payload")
        app_folders = (
            [f for f in os.listdir(payload_dir) if f.endswith(".app")]
            if os.path.isdir(payload_dir)
            else []
        )
        if not app_folders:
            print(f"ÙÛÚµØ¯ÛØ±Û .app ÙÛØ¯ÛØ²Ø±Ø§ÛÛÙÛ ÙÛ {target_ipa}!")
            continue

        app_dir = os.path.join(payload_dir, app_folders[0])
        plist_path = os.path.join(app_dir, "Info.plist")
        exec_name = None

        if os.path.isfile(plist_path):
            try:
                with open(plist_path, "rb") as fp:
                    pl = plistlib.load(fp)

                exec_name = pl.get("CFBundleExecutable")
                base_name = (
                    pl.get("CFBundleDisplayName")
                    or pl.get("CFBundleName")
                    or exec_name
                    or "App"
                )
                clean_name = str(base_name).replace("â¨", "").replace("ð", "").strip()
                suffix = " - ashtemobile"

                if not clean_name.endswith(suffix.strip()):
                    new_name = f"{clean_name}{suffix}"
                    pl["CFBundleDisplayName"] = new_name
                    pl["CFBundleName"] = new_name
                    with open(plist_path, "wb") as fp:
                        plistlib.dump(pl, fp)

                for strings_file in glob.glob(
                    os.path.join(app_dir, "**", "InfoPlist.strings"), recursive=True
                ):
                    if os.path.isfile(strings_file):
                        os.remove(strings_file)
            except Exception as e:
                print(f"â ï¸ ÙÛÚµÛ ÙÛ Info.plist: {e}")

        if not exec_name:
            exec_name = os.path.splitext(app_folders[0])[0]

        main_exec = os.path.join(app_dir, exec_name)
        if not os.path.isfile(main_exec):
            print(f"â ï¸ ÙØ§ÛÙÛ Ø¬ÛØ¨ÛØ¬ÛÚ©ÛØ± ÙÛØ¯ÛØ²Ø±Ø§ÛÛÙÛ: {main_exec}")
            continue

        for dylib_name in selected_dylibs:
            dest_dylib = os.path.join(app_dir, dylib_name)
            shutil.copy2(dylib_name, dest_dylib)
            os.chmod(dest_dylib, 0o755)
            load_path = f"@executable_path/{dylib_name}"
            try:
                added = inject_library(main_exec, load_path)
                print(
                    f"  - {dylib_name}: {'inject Ú©Ø±Ø§' if added else 'Ù¾ÛØ´ØªØ± ÙÛØ¨ÙÙ ÛØ§Ù ÙÛÚ¯ÙÙØ¬Ø§'}"
                )
            except Exception as e:
                print(f"  - {dylib_name}: ÙÛÚµÛ ÙÛ inject -> {e}")

        tmp_zip = f"{target_ipa}.repack.zip"
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
        zip_directory_preserve_mode(work_dir, tmp_zip)
        os.replace(tmp_zip, target_ipa)
        shutil.rmtree(work_dir)
        print(f"Ù¾ÚÛØ³ÛÛ Ø¨ÛØ³ØªÙÛÙÛÛ {target_ipa} Ø¨Û Ø³ÛØ±Ú©ÛÙØªÙÙÛÛ Ú©ÛØªØ§ÛÛ ÙØ§Øª!")


if __name__ == "__main__":
    inject()
