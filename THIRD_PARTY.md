# 第三方组件与品牌

本项目由社区独立开发。Anycubic Slicer Next、Bambu Studio 与 Codex 由各自的提供方发布。仓库和安装包均不附带这三款应用、厂商账号或设备凭据。相关商标归各自权利人所有。

## 随包材料

- [简体中文安装向导翻译](https://github.com/kira-96/Inno-Setup-Chinese-Simplified-Translation)由 Kira 维护。仓库保留[译文](vendor/ChineseSimplified.isl)与[原 MIT 许可](vendor/translation-LICENSE.txt)。
- Windows 构建使用 Python 3.13、PyInstaller 和 [requirements.lock](requirements.lock) 所列组件。[许可收集脚本](tools/licenses.py)校验版本并按发行包复制许可文件。`notices/组件索引.txt` 列出运行和构建环境中的依赖，目录内有原文。索引同时包含仅用于测试和打包的工具。
- 工作台的许可目录为安装目录下的 `第三方许可`。独立 Codex 插件副本位于 `plugins/slicer-studio/notices`。
- 盘面预览为随附示例模型切片的输出。实际运行需另行安装对应官方切片器并遵守其条款。

项目自身的授权不改变第三方组件的许可。重新分发时请保留随附声明。
