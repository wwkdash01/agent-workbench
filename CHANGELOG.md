# 更新记录

## 未发布

- 新增本机 Compose 预览，可保存核查单、引用到对话并恢复历史。
- 新增中英文仓库首页、开发指南、业务示例和持续集成检查。
- Python 源码与依赖移入 `backend/`。源码部署时使用 `pip install -r backend/requirements.txt` 和 `uvicorn --app-dir backend workbench.main:create_app --factory`。容器仍从仓库根目录构建。
- 未配置团队时隐藏空的数字员工分组和无效的委派按钮。
