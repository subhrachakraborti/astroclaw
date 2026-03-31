# AstroClaw: The future! - Dockerfile
# Ubuntu 22.04 with Python 3.12

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install required system dependencies
RUN apt-get update && apt-get install -y \
    software-properties-common \
    curl \
    wget \
    gnupg \
    ca-certificates \
    build-essential \
    gcc \
    g++ \
    make \
    git \
    libffi-dev \
    && rm -rf /var/lib/apt/lists/*

# Add deadsnakes PPA for Python 3.12
RUN add-apt-repository -y ppa:deadsnakes/ppa && \
    apt-get update && apt-get install -y \
    python3.12 \
    python3.12-venv \
    python3.12-dev \
    && rm -rf /var/lib/apt/lists/*

# Create virtual environment using Python 3.12
RUN python3.12 -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"
ENV VIRTUAL_ENV="/opt/venv"

# Set working directory
WORKDIR /app

# Copy requirements first for better layer caching
COPY requirements.txt .
RUN pip3.12 install --upgrade pip setuptools wheel && \
    pip3.12 install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
COPY public/ ./public/

# Create non-root user for security
RUN useradd -m -s /bin/bash astroclaw && \
    chown -R astroclaw:astroclaw /app
USER astroclaw

# Expose FastAPI port
EXPOSE 8000

# Run the application bound to 0.0.0.0:8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
