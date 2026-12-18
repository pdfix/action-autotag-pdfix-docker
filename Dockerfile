FROM python:3.13-slim

# Update system and Install python3 and necessary dependencies
RUN apt-get update && \
    apt-get install -y \
    python3-pip \
    python3-venv \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /usr/autotag/

# Create a virtual environment and install dependencies
ENV VIRTUAL_ENV=venv
RUN python3 -m venv venv
ENV PATH="$VIRTUAL_ENV/bin:$PATH"
COPY requirements.txt /usr/autotag/
RUN pip install --no-cache-dir -r requirements.txt && rm -rf /root/.cache/pip

# Copy config.json and the source code
COPY config.json /usr/autotag/
COPY src /usr/autotag/src

# PDFix SDK versions (linux/amd64 only, old versions were not released for arm64)
COPY sdk-linux_x86_64 /usr/autotag/sdk

# License
LABEL license="https://pdfix.net/terms (PDFix SDK)"

ENTRYPOINT ["/usr/autotag/venv/bin/python3", "/usr/autotag/src/main.py"]
