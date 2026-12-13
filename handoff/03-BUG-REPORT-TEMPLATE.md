# 03 · Bug 报告与修复交付格式

## 一、测试报告（`TEST-REPORT.md`）

开头写环境与结论：

```markdown
# 3.4.0 测试报告

- 测试日期：YYYY-MM-DD
- 系统 / Python / Node：Windows 11 x64 / 3.12.x / 22.x
- 安装方式：install.cmd（全新）
- 服务端口：18966
- 结论：通过 X 项，失败 Y 项，阻塞 Z 项；P0 a 个，P1 b 个，P2 c 个
```

正文逐条列用例：

```markdown
## A1 B 站单视频解析 — 通过

- 请求：POST /api/download-center/resolve {"urls":["https://www.bilibili.com/video/BV1GJ411x7h7"]}
- 实际：platform=bilibili, kind=single, best_height=1080, episodes=1
- 证据：见 evidence/A1-resolve.json
```

失败用例：

```markdown
## B9 取消清理 — 失败（P1）

- 复现：connections=16 下载 100 MB 直链，进度到 40% 时点取消
- 实际：任务变 canceled，但输出目录残留 .xxx.mp4.fastdl/ 目录与 3 个 .part
- 期望：取消后 5 秒内清理临时目录
- 证据：evidence/B9-before.png, evidence/B9-tree.txt
- 定位：integrations/fast_download.py download() 的 finally 分支
```

## 二、修复清单（`FIX-LOG.md`）

每个修复一条：

```markdown
### FIX-01 取消后清理 .fastdl 临时目录（对应 B9）

- 根因：download() 只在成功路径删除临时目录，Cancelled 直接抛出
- 改动：integrations/fast_download.py（+6/-2）
- 影响面：所有多连接下载；单连接路径不变
- 验证：重跑 B9，取消后目录无残留；重跑 B6 对比 1/16 连接哈希一致
- 回归：python -m unittest discover -s tests -p "test_*.py"（X passed）
```

## 三、证据目录

```
evidence/
├─ A1-resolve.json          接口原始响应
├─ B2-ffprobe.txt           产物 ffprobe 输出
├─ C6-queue.png             界面截图
└─ logs/server.log          相关时段日志（去掉无关行）
```

## 四、修复规则

1. 最小改动：一个修复只解决一个问题，不做顺手重构。
2. 先复现再改：报告里必须有失败证据；修完有通过证据。
3. 不降低既有能力：不得为了让用例通过而禁用功能、放宽校验、伪造返回。
4. 不引入新依赖，除非在报告里单独说明理由与许可证。
5. 不修改版本号、产品名、`LICENSE`、`NOTICE`、`THIRD_PARTY_NOTICES.md`。
6. 每次改完至少跑：
   - `python -m py_compile <改动文件>`
   - `node --check <改动文件>`（JS）
   - `python -m unittest discover -s tests -p "test_*.py"`
   - `node --test tests/test_dedup_ui.mjs tests/test_progress_ui.mjs tests/test_sheet_limit.mjs`
7. 前端改动后清缓存（`?v=` 版本号或强制刷新）再截图，避免旧资源干扰结论。
8. 提交信息用 `fix(download-center): ...` / `test(download-center): ...` 格式，一个提交一个主题。

## 五、交付物清单

- `TEST-REPORT.md`
- `FIX-LOG.md`
- `evidence/`（截图、JSON、日志、ffprobe 输出）
- 代码改动（保持 git 可追溯；不要打包虚拟环境或产物）
- 已知未修项与原因（单独一节，不藏在通过项里）
