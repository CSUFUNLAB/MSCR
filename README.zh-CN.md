# MSCR 实验复现

本仓库提供 MSCR、对比方法、消融、数据准备和执行验证代码。`data_splits/` 只保留从原始数据中选取窗口所需的索引、策略分配和校验值。请将数据集、模型、冻结输入和运行输出保存在仓库外。实验版本与方法对应关系见[实验说明](docs/version.md)。

## 本地检查

使用 CPython 3.12，SQLite 需支持 FTS5 和 JSON。在仓库根目录运行下列命令即可校验源码、执行合成测试和演示一次实际恢复写入。此步骤不需要模型或下载数据。

~~~sh
python -B -X utf8 reproduce.py --verify
~~~

## 复现历史响应下的实验

如已获授权取得完整输入，请把 `../MSCR_frozen` 换成该目录，输出目录应为空或尚未创建。以下命令运行全部八个阶段，然后核对 24 份实验输出。需要分阶段执行时可加 `--only dialogue` 等参数。

~~~sh
python -B -X utf8 run_suite.py --input ../MSCR_frozen --output ../results --workers 4
python -B -X utf8 tools/check_suite.py ../results
~~~

主实验逐窗口重新执行查询、候选修复、写入和验收，输出见 `dialogue/summary.csv`。外部控制器的判断和部分官方评分沿用本地存档，GPQA 缺失原答的记录只能复核状态。仅凭此公开仓库无法重建当时的模型采样。

## 从原始数据开始

按[数据准备](docs/datasets.md)取得相应数据。下面的命令使用一个 CamRest676 窗口和本地兼容 llama.cpp 的服务验证主流程。准备数据和外部控制器需联网，模型权重另行提供。全部模型的启动参数、九种方法与各附录实验的执行入口见[英文说明](README.md)。

~~~sh
python tools/prepare_data.py --list-urls
python tools/prepare_data.py --raw ../inputs --out ../tiny --dataset CamRest676 --limit 1
python -B -X utf8 run_experiment.py live --input ../tiny --output ../fresh-small --methods MSCR Direct Full Reflexion Self-Refine --server qwen=http://127.0.0.1:18981/v1 --force-model qwen --ablations --subsets
~~~

实测模型生成会随权重、服务端和采样配置变化。校验历史输出时请使用对应的冻结输入。
