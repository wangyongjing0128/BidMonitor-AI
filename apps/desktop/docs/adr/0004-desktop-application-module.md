# 在 GUI 与核心实现之间建立桌面 Module

桌面版建立一个具有小型 Interface 的 Module，统一承载运行配置、单次采集、监控生命周期、结果状态和通知进度。GUI、CLI 和自动化测试通过同一 seam 使用这些能力，不再直接修改 `core.config`、调用 `_init_crawlers()` 或分别拼接通知流程。

## Consequences

现有核心实现可以逐步迁移到 Module 后面，不要求一次性重写。重构的验收重点是调用者和测试能够只依赖 Interface，而不是增加一个仍需了解全部内部细节的浅包装。
