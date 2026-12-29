# 保留 Python/Tkinter 并渐进重构

桌面版继续使用 Python/Tkinter，通过拆分 GUI 职责和改善交互完成演进，不在当前规划周期迁移到 Electron 或 Tauri。这样可以复用现有业务实现，将 Windows 交付与 UI 重写解耦；只有具体交互需求经原型证明难以合理满足时，才重新评估技术替换。

## Considered Options

- **Electron 或 Tauri**：可以提供不同的界面技术选择，但会引入整体重写、新运行时和新的打包体系，使交付风险与业务回归同时扩大，因此当前不采用。
