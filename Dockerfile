# One image for every command in the repository ([project.scripts] in pyproject.toml).
#
# Build (from the repository root):
#   docker build -t changedetection .
#   docker build -t changedetection-parquet --build-arg EXTRAS="--extra parquet" .
#
# Run a command; its arguments follow it:
#   docker run --rm changedetection generate-datachange --help
#   docker run --rm changedetection wsf-extract --help
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

# rasterio's wheel needs libexpat, which the slim image does not include.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

# Which optional dependency groups to install from pyproject.toml.
# Default: all (parquet, postgres, wsf). For a smaller image, for example:
#   --build-arg EXTRAS="--extra parquet"
ARG EXTRAS="--all-extras"

# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project ${EXTRAS}

# Then the code, installed as the project so the commands are on PATH.
COPY README.md LICENSE ./
COPY src ./src
RUN uv sync --frozen --no-dev ${EXTRAS}

CMD ["generate-datachange", "--help"]
