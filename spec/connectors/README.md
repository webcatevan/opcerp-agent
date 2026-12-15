# 连接器规格目录

每个对接的 ERP 一份规格：`spec/connectors/<connector_id>.md`。

**如何开发新连接器：** [`development.md`](development.md)（开发规范）。

SPI 方法级契约：[`../architecture/connector-spi.md`](../architecture/connector-spi.md)。  
部署与注册：[`../architecture/deployment-and-connectors.md`](../architecture/deployment-and-connectors.md)。  
逻辑结果归一化：[`../data/tool-result-schemas.md`](../data/tool-result-schemas.md)。

| 连接器 | 状态 | 文档 |
| --- | --- | --- |
| `opcerp` | 首发 / 已定稿 | [`opcerp.md`](opcerp.md) |
| （未来）其它 ERP | — | 按 [`development.md`](development.md) 新增 |

Core 只依赖 SPI；差异全部写在对应连接器规格与实现包中。
