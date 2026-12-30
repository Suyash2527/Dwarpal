FROM python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0 DWARPAL_DATA=/data
# The policy engine needs libatomic, which the slim image leaves out.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY dwarpal dwarpal
COPY policies policies
COPY results results
RUN useradd --uid 10001 dwarpal && mkdir /data && chown dwarpal /data
USER dwarpal
VOLUME /data
EXPOSE 8787
HEALTHCHECK --interval=10s --start-period=15s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8787/api/health')"]
CMD ["python", "-m", "dwarpal", "serve"]
