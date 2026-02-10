"""消息传输层 — 抽象接口 + 适配器实现

通过 MessageTransport 抽象接口隔离 core/ 层与具体微信操控方案。
适配器实现（如 PyWeChatAdapter）可随时替换为 hook、API 等方案。
"""
