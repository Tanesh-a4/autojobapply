FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# Install LaTeX (pdflatex + common resume packages) and minimal system utilities
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    texlive-latex-base \
    texlive-latex-extra \
    texlive-fonts-recommended \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /tmp/build
COPY requirements.txt ./requirements.txt

# Install Python dependencies + Playwright + headless Chromium + OS deps
RUN pip install --upgrade pip \
    && pip install -r requirements.txt "playwright>=1.48.0" \
    && playwright install chromium \
    && playwright install-deps chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/* /tmp/build

# Hugging Face Spaces runs containers as non-root UID 1000
RUN useradd -m -u 1000 user
USER user

ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    HOST=0.0.0.0 \
    PORT=7860 \
    DATA_DIR=/home/user/app/data

WORKDIR /home/user/app
COPY --chown=user:user . /home/user/app
RUN mkdir -p /home/user/app/data

EXPOSE 7860

CMD ["python", "run.py"]
