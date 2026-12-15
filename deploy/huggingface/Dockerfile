# SPC 科研控制台 · 在线演示站（服务器版，Hugging Face Spaces 的 Docker 方式）
# 不要直接在仓库里构建这个文件：先运行 python3 deploy/huggingface/prepare_space.py --out 某个文件夹，
# 它会把这个 Dockerfile 和需要的程序文件整理到一起，再把那个文件夹上传到你的 Space。
FROM python:3.12-slim

RUN pip install --no-cache-dir "numpy==2.5.5" "cryptography==50.0.1"

# Hugging Face Spaces 用 uid 1000 运行容器
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PYTHONUNBUFFERED=1 \
    SPC_LAB_DEMO=1 \
    SPC_LAB_DEMO_SHARED=1 \
    SPC_LAB_MULTIUSER=1 \
    SPC_LAB_DEMO_RESET_MIN=60 \
    SPC_LAB_HOME=/tmp/spc-lab \
    PORT=7860
WORKDIR /home/user/app

COPY --chown=user spc-lab/spc_lab ./spc-lab/spc_lab
COPY --chown=user datasets ./datasets
COPY --chown=user docs ./docs
COPY --chown=user run_demo.py ./run_demo.py

EXPOSE 7860
CMD ["python", "run_demo.py"]
