# Dependabot moves the digest to new builds of this tag
FROM ghcr.io/astral-sh/uv:python3.14-trixie-slim@sha256:4648f52de7c1fa4f0c72f5db9e57aac7eb079ffa2c0be692b7fe39ac0fd50fd3

LABEL org.opencontainers.image.title="e-note-ion" \
      org.opencontainers.image.description="Cron-based content scheduler for Vestaboard split-flap displays" \
      org.opencontainers.image.source="https://github.com/JasonPuglisi/e-note-ion" \
      org.opencontainers.image.licenses="MIT"

WORKDIR /app

# Compile bytecode at install time (faster startup) and use copy mode
# so layer snapshots aren't affected by hardlink counts.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

# Install dependencies before copying source for better layer caching. uv also
# installs the project itself (editable, via [build-system] + [tool.uv] package
# = true), which registers the package metadata that integrations/http.py reads
# for the outbound User-Agent string.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Copy source, config example, and bundled contrib content.
# Every root module, by glob. Enumerating them by hand shipped v1.24.0 without
# healthalert.py, and because health.py imports it lazily the container started
# fine and then raised ModuleNotFoundError on a timer 60s later — past every
# check that existed. A glob cannot drift from the filesystem.
COPY *.py config.example.toml ./
COPY integrations/ ./integrations/
COPY content/contrib/ ./content/contrib/

# Create user content directory and runtime data directory, then drop to a
# non-root user. The data/ directory stores persistent runtime state
# (e.g. health event log) that survives container restarts via an anonymous
# Docker volume — no user-visible mount is required.
RUN mkdir -p content/user data \
    && chown -R nobody:nogroup /app

USER nobody

# Put the venv on PATH so `python` resolves without needing `uv run`.
ENV PATH="/app/.venv/bin:$PATH"

VOLUME ["/app/content/user", "/app/data"]

# Uncomment and adjust if using the webhook listener with bind = "0.0.0.0".
# Map the same port with -p 8080:8080 (or equivalent) in your docker run / compose.
# EXPOSE 8080

CMD ["python", "scheduler.py"]
