# dna-api's dependencies only: its code is bind-mounted from the folder at run time (see
# ../docker-compose.yml).
FROM python:3.12-slim

COPY pyproject.toml /tmp/deps/dna-api.toml
# The dependencies and the postgres extra, read from pyproject.toml so the list lives in one
# place; dna-api itself is put on PYTHONPATH instead of installed.
RUN python -c "import tomllib; p = tomllib.load(open('/tmp/deps/dna-api.toml', 'rb'))['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['postgres']))" > /tmp/deps/dna-api.txt \
 && pip install --no-cache-dir -r /tmp/deps/dna-api.txt

ENV PYTHONPATH=/work/dna-api \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /work/dna-api
EXPOSE 8010
CMD ["uvicorn", "dna_api.app:app", "--host", "0.0.0.0", "--port", "8010"]
