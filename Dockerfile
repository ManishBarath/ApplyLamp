# Everything the agent needs, on Linux, macOS and Windows. Your files stay in this folder, not in the image.
FROM python:3.13-slim
ENV JOB_HUNTER_DOCKER=1 PLAYWRIGHT_BROWSERS_PATH=/browsers PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
RUN apt-get -o Acquire::Retries=5 update && apt-get -o Acquire::Retries=5 install -y --no-install-recommends git libatomic1 poppler-utils && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir --root-user-action=ignore -r /requirements.txt
RUN playwright install --with-deps --only-shell chromium && chmod -R a+rX /browsers && rm -rf /var/lib/apt/lists/*
WORKDIR /app
USER 1000:1000
CMD ["python", "-m", "jobhunter.web"]
