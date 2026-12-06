#!/usr/bin/env python3
"""Build a recovery zip (for `adb sideload`) from the port's images.

Usage: make_sideload.py <base ROM zip> <image dir> <output zip>

<image dir> holds system.img, vendor.img, odm.img (raw, not sparse), boot.img, dtbo.img and vbmeta.img.

The base ROM's own zip is the template: its recovery installer binary (update-binary) and its empty super
metadata image (the device's partition geometry) are reused as they are. The install script follows the base
ROM's: check the device, rebuild the dynamic partitions (system, vendor and odm only, sized to the images),
write each image as a full block image (`<name>.new.dat` with a transfer list that writes every block), then
boot, dtbo and vbmeta. Nothing else on the phone is touched; data has to be formatted from recovery afterwards.

The zip is not signed with a key recovery trusts, so recovery asks whether to install it anyway.
"""
import os
import sys
import zipfile

BLOCK = 4096
CHUNK = 1024                      # blocks per "new" command, as the AOSP OTA tools split them
GROUP, GROUP_SIZE = "qti_dynamic_partitions", 6438256640
PARTS = ("system", "vendor", "odm")


def transfer_list(blocks):
    cmds = [f"new 2,{a},{min(a + CHUNK, blocks)}" for a in range(0, blocks, CHUNK)]
    return "\n".join(["4", str(blocks), "0", "0"] + cmds) + "\n"


def script(sizes):
    s = ['assert(getprop("ro.product.device") == "cepheus" || getprop("ro.build.product") == "cepheus" || '
         'abort("E3004: This package is for device: cepheus; this device is " + getprop("ro.product.device") + "."););',
         'ui_print("ColorOS 17 for the Xiaomi Mi 9 (cepheus): experimental port");',
         'assert(update_dynamic_partitions(package_extract_file("dynamic_partitions_op_list"), '
         'package_extract_file("unsparse_super_empty.img")));']
    share = {"system": 0.6, "vendor": 0.2, "odm": 0.02}
    for p in PARTS:
        s += [f'ui_print("Writing {p}...");', f"show_progress({share[p]:.6f}, 0);",
              f'block_image_update(map_partition("{p}"), package_extract_file("{p}.transfer.list"), "{p}.new.dat", '
              f'"{p}.patch.dat") || abort("E1001: Failed to write {p}.");']
    s += ['delete_recursive("/data/dalvik-cache");', 'delete_recursive("/data/system/package_cache");',
          'ui_print("Writing boot, dtbo, vbmeta...");',
          'package_extract_file("boot.img", "/dev/block/bootdevice/by-name/boot");',
          'package_extract_file("dtbo.img", "/dev/block/bootdevice/by-name/dtbo");',
          'package_extract_file("vbmeta.img", "/dev/block/by-name/vbmeta");',
          'ui_print("Done. Coming from another ROM: Factory reset > Format data before rebooting.");',
          "set_progress(1.000000);"]
    return "\n".join(s) + "\n"


def op_list(sizes):
    lines = ["# cepheus port: system, vendor and odm only", "remove_all_groups", f"add_group {GROUP} {GROUP_SIZE}"]
    lines += [f"add {p} {GROUP}" for p in PARTS]
    lines += [f"resize {p} {sizes[p]}" for p in PARTS]
    assert sum(sizes.values()) <= GROUP_SIZE, "images do not fit the dynamic partition group"
    return "\n".join(lines) + "\n"


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    base, images, out = sys.argv[1:]
    sizes = {}
    for p in PARTS:
        n = os.path.getsize(f"{images}/{p}.img")
        assert n % BLOCK == 0, f"{p}.img is not a whole number of 4 KiB blocks"
        with open(f"{images}/{p}.img", "rb") as f:
            assert f.read(4) != b"\x3a\xff\x26\xed", f"{p}.img is sparse; a raw image is needed"
        sizes[p] = n
    with zipfile.ZipFile(base) as b:
        binary = b.read("META-INF/com/google/android/update-binary")
        super_empty = b.read("unsparse_super_empty.img")
    tmp = out + ".part"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        z.writestr("META-INF/com/google/android/update-binary", binary)
        z.writestr("META-INF/com/google/android/updater-script", script(sizes))
        z.writestr("dynamic_partitions_op_list", op_list(sizes))
        z.writestr("unsparse_super_empty.img", super_empty)
        for p in PARTS:
            z.writestr(f"{p}.transfer.list", transfer_list(sizes[p] // BLOCK))
            z.writestr(f"{p}.patch.dat", b"")
            z.write(f"{images}/{p}.img", f"{p}.new.dat")
        for f in ("boot.img", "dtbo.img", "vbmeta.img"):
            z.write(f"{images}/{f}", f)
    os.replace(tmp, out)
    print(f"sideload zip: {out} ({os.path.getsize(out) / 2**30:.2f} GiB); "
          + ", ".join(f"{p} {sizes[p]} bytes" for p in PARTS))


if __name__ == "__main__":
    main()
