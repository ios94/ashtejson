import glob
import os
import plistlib
import shutil
import zipfile
import lief

DYLIBS = [
    "AlertAshte.dylib",
    "ashte1.dylib",
    "ashte2.dylib",
    "ashte3.dylib",
    "ashte4.dylib",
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
                info.external_attr = (stat_mode := (0o100000 | mode)) << 16
                with open(full_path, "rb") as f:
                    zf.writestr(info, f.read())


def inject() -> None:
    ipa_list = sorted(glob.glob("ipas/*.ipa"))
    if not ipa_list:
        print("هیچ فایلێکی IPA نەدۆزرایەوە!")
        return

    available_dylibs = [d for d in DYLIBS if os.path.isfile(d)]
    if not available_dylibs:
        print("هیچ فایلێکی .dylib لە فۆڵدەری سەرەکیدا نەدۆزرایەوە!")
        return

    work_dir = "extracted_ipa"

    for target_ipa in ipa_list:
        print(f"\nدەستپێکردنی کار لەسەر: {target_ipa}")
        if os.path.exists(work_dir):
            shutil.rmtree(work_dir)
        os.makedirs(work_dir, exist_ok=True)

        with zipfile.ZipFile(target_ipa, "r") as zip_ref:
            zip_ref.extractall(work_dir)

        payload_dir = os.path.join(work_dir, "Payload")
        app_folders = [f for f in os.listdir(payload_dir) if f.endswith(".app")] if os.path.isdir(payload_dir) else []
        if not app_folders:
            print(f"فۆڵدەری .app نەدۆزرایەوە لە {target_ipa}!")
            continue

        app_dir = os.path.join(payload_dir, app_folders[0])
        plist_path = os.path.join(app_dir, "Info.plist")
        exec_name = None

        if os.path.isfile(plist_path):
            try:
                with open(plist_path, "rb") as fp:
                    pl = plistlib.load(fp)

                exec_name = pl.get("CFBundleExecutable")
                base_name = pl.get("CFBundleDisplayName") or pl.get("CFBundleName") or exec_name or "App"
                clean_name = str(base_name).replace("✨", "").replace("🌟", "").strip()
                suffix = " - ashtemobile"

                if not clean_name.endswith(suffix.strip()):
                    new_name = f"{clean_name}{suffix}"
                    pl["CFBundleDisplayName"] = new_name
                    pl["CFBundleName"] = new_name
                    with open(plist_path, "wb") as fp:
                        plistlib.dump(pl, fp)

                for strings_file in glob.glob(os.path.join(app_dir, "**", "InfoPlist.strings"), recursive=True):
                    if os.path.isfile(strings_file):
                        os.remove(strings_file)
            except Exception as e:
                print(f"⚠️ هەڵە لە Info.plist: {e}")

        if not exec_name:
            exec_name = os.path.splitext(app_folders[0])[0]

        main_exec = os.path.join(app_dir, exec_name)
        if not os.path.isfile(main_exec):
            print(f"⚠️ فایلی جێبەجێکەر نەدۆزرایەوە: {main_exec}")
            continue

        for dylib_name in available_dylibs:
            dest_dylib = os.path.join(app_dir, dylib_name)
            shutil.copy2(dylib_name, dest_dylib)
            os.chmod(dest_dylib, 0o755)
            load_path = f"@executable_path/{dylib_name}"
            try:
                added = inject_library(main_exec, load_path)
                print(f"  - {dylib_name}: {'inject کرا' if added else 'پێشتر هەبوو یان نەگونجا'}")
            except Exception as e:
                print(f"  - {dylib_name}: هەڵە لە inject -> {e}")

        tmp_zip = f"{target_ipa}.repack.zip"
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
        zip_directory_preserve_mode(work_dir, tmp_zip)
        os.replace(tmp_zip, target_ipa)
        shutil.rmtree(work_dir)
        print(f"پڕۆسەی بەستنەوەی {target_ipa} بە سەرکەوتوویی کۆتایی هات!")


if __name__ == "__main__":
    inject()
