# 发布到 PyPI

发布目标：<https://pypi.org>（Python 官方包索引）。装包命令 `pip install moyu-zhihu`，
装完后的命令是 `zht`。发布后包名就固定了，改名前先想清楚。

## 一次性准备

1. 注册 <https://pypi.org/account/register/>，并开启两步验证。
2. 在 Account settings → API tokens 创建 token。
   第一次发布建议用账号级 token；项目建好后可以换成只允许该项目的 token。
3. 本地装构建工具：

   ```bash
   pip install build twine
   ```

4. 不要在仓库里保存 token。用环境变量即可：

   ```bash
   export TWINE_USERNAME=__token__
   export TWINE_PASSWORD=pypi-xxxx        # Windows: setx TWINE_PASSWORD "..."
   ```

## 每次发布

1. 改版本号，只改一处：`src/zhtui/__init__.py` 里的 `__version__`
   （`pyproject.toml` 用 `dynamic = ["version"]` 从这里读）。
2. 跑测试：

   ```bash
   pytest
   ```

3. 构建并检查产物：

   ```bash
   python -m build
   python -m twine check dist/*
   ```

   会得到 `dist/moyu_zhihu-<版本>-py3-none-any.whl` 和 `.tar.gz`。

4. 先在 TestPyPI 试一遍（可选，但建议）：

   ```bash
   python -m twine upload --repository testpypi dist/*
   pip install --index-url https://test.pypi.org/simple/ \
       --extra-index-url https://pypi.org/simple moyu-zhihu
   zht --version
   ```

5. 正式上传：

   ```bash
   python -m twine upload dist/*
   ```

6. 验证线上包：

   ```bash
   pip install -U moyu-zhihu
   zht --version
   ```

## 注意

- 同一个版本号不能重复上传；改了内容就升版本（0.1.1、0.2.0……）。
- 首次发布后，可以在 PyPI 项目的 Settings → Publishing 里配置
  Trusted Publishing（GitHub Actions + OIDC），以后打 tag 自动发布，不用手动传 token。
- PyPI 上的 README 来自仓库的 `README.md`；相对链接会失效，文档里请用完整 GitHub 链接。
