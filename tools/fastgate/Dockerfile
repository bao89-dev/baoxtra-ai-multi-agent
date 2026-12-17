FROM python:3.12-slim
RUN python -m pip install --no-cache-dir ruff==0.11.12 mypy==1.16.0
COPY check.py /opt/check.py
USER 65534:65534
WORKDIR /work
