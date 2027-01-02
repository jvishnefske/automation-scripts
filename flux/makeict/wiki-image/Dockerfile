# MediaWiki with the PostgreSQL driver, running as www-data. The official image ships only
# mysqli and sqlite, and flux/makeict/wiki.yaml runs the wiki on the CloudNativePG cluster
# wiki-pg. Apache listens on 8080 because an unprivileged user cannot bind port 80.
FROM docker.io/library/mediawiki:1.43.0@sha256:18a1100a1ab59341f0827ac67c063b6311fb27d97c4485be4964c2f02ba483ee

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends libpq5 libpq-dev; \
    docker-php-ext-install -j "$(nproc)" pgsql; \
    apt-get purge -y --auto-remove libpq-dev; \
    rm -rf /var/lib/apt/lists/*; \
    php -m | grep -qx pgsql; \
    sed -i 's/^Listen 80$/Listen 8080/' /etc/apache2/ports.conf; \
    sed -i 's/<VirtualHost \*:80>/<VirtualHost *:8080>/' /etc/apache2/sites-available/000-default.conf; \
    grep -qx 'Listen 8080' /etc/apache2/ports.conf; \
    grep -q '<VirtualHost \*:8080>' /etc/apache2/sites-available/000-default.conf

EXPOSE 8080
USER www-data
