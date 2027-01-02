# MediaWiki with the PostgreSQL driver. The official image ships only mysqli and sqlite, and
# flux/makeict/wiki.yaml runs the wiki on the CloudNativePG cluster wiki-pg.
FROM docker.io/library/mediawiki:1.43.0@sha256:18a1100a1ab59341f0827ac67c063b6311fb27d97c4485be4964c2f02ba483ee

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends libpq5 libpq-dev; \
    docker-php-ext-install -j "$(nproc)" pgsql; \
    apt-get purge -y --auto-remove libpq-dev; \
    rm -rf /var/lib/apt/lists/*; \
    php -m | grep -qx pgsql
