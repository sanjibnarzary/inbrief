FROM ubuntu:26.04

ENV DEBIAN_FRONTEND=noninteractive \
	OPENSSL_CONF=/etc/ssl/openssl-inbrief.cnf \
	PYTHONUNBUFFERED=1 \
	PIP_DISABLE_PIP_VERSION_CHECK=1 \
	VIRTUAL_ENV=/opt/venv \
	PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
	&& apt-get install -y --no-install-recommends \
		ca-certificates \
		fonts-dejavu-core \
		python3 \
		python3-venv \
		tzdata \
	&& python3 -m venv "$VIRTUAL_ENV" \
	&& apt-get clean \
	&& rm -rf /var/lib/apt/lists/*

COPY openssl-inbrief.cnf /etc/ssl/openssl-inbrief.cnf

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY network_config.py /app/network_config.py
COPY . .

EXPOSE 8000

CMD ["python", "webapp.py", "--host", "0.0.0.0", "--port", "8000"]
