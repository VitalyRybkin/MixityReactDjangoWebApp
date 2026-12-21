#!/usr/bin/env sh

set -eu

case "${MIXITY_STARTUP_MODE-backend}" in
    backend)
        echo "Applying migrations..."
        python manage.py migrate --noinput

        echo "DJANGO_SEED_DATA=${DJANGO_SEED_DATA:-False}"

        case "${DJANGO_SEED_DATA:-False}" in
            True|true|TRUE|1)
                echo "Seeding groups and users..."
                python manage.py seed_data --allow-non-debug
                ;;
            *)
                echo "Skipping seed data."
                ;;
        esac

        echo "Collecting static files..."
        python manage.py collectstatic --noinput
        ;;
    daphne)
        echo "Skipping Django initialization for Daphne."
        ;;
    *)
        echo "Invalid MIXITY_STARTUP_MODE. Expected backend or daphne." >&2
        exit 1
        ;;
esac

echo "Starting application..."
exec "$@"
