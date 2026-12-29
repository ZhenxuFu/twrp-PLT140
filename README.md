# twrp-PLT140 (GitHub Actions 云端编译)

这个仓库只做一件事：在 GitHub 云端把 **OPPO PLT140（OPPO A6x / MT6835）** 的 TWRP recovery 编出来，产物是 `vendor_boot-twrp-PLT140.img`（刷到 `vendor_boot_a`）。

## 用法

1. 在 GitHub 新建一个仓库（public/private 都行，不要勾选 "Add a README"）。
2. 把本目录下的所有文件/文件夹拖进 **Add file → Upload files**（保持目录结构，包括 `.github` 文件夹），Commit。
3. 等 Actions 自动跑完（或到 **Actions** 页点 **Build TWRP (PLT140 / MT6835) → Run workflow**）。
4. 成功后在该次运行页面底部 **Artifacts → vendor_boot-twrp-PLT140** 下载 zip，解压出 `vendor_boot-twrp-PLT140.img`。

## 刷入（手机上）

```bash
adb reboot bootloader
fastboot flash vendor_boot_a vendor_boot-twrp-PLT140.img
fastboot reboot recovery
```

回滚：`fastboot flash vendor_boot_a stock/vendor_boot_a.img`（原厂备份在本地 `D:\DevicesTree\stock\vendor_boot_a.img`，没放在这个仓库里）。

## 目录

- `.github/workflows/build.yml` — Actions 工作流（装依赖 → repo sync twrp-14.1 → 编译 → 重打包 → 上传 artifact）
- `device/oppo/PLT140/` — device tree（BoardConfig / fstab / twrp.flags / prebuilt dtb / 重打包脚本）
- `parts/` — 分片存放的 `kernel`（3 片）和原厂 `vendor_boot_a.img`（4 片），workflow 里 `cat` 拼回
