#!/usr/bin/env bash

set -u

PROJECT_DIR="/opt/MixityReactDjangoWebApp"
BACKUP_DIR="$PROJECT_DIR/backups/postgres"
MEDIA_BACKUP_DIR="$PROJECT_DIR/backups/media"

DISK_WARNING=80
DISK_CRITICAL=90
INODE_WARNING=80
INODE_CRITICAL=90

BACKUP_MAX_AGE_MINUTES=$((26 * 60))

ERRORS=0
WARNINGS=0
DEGRADED=0

ALERT_LINES=()


ok() {
    echo "OK: $1"
}

warning() {
    echo "WARNING: $1"
    WARNINGS=$((WARNINGS + 1))
}

critical() {
    local message="$1"

    echo "CRITICAL: $message"

    ALERT_LINES+=("CRITICAL: $message")
    ERRORS=$((ERRORS + 1))
}

degraded() {
    local message="DEGRADED: Notification delivery: $1"
    echo "$message"
    ALERT_LINES+=("$message")
    DEGRADED=$((DEGRADED + 1))
}


echo "========================================"
echo "Mixity monitoring"
echo "Date: $(date '+%Y-%m-%d %H:%M:%S %Z')"
echo "========================================"


# --------------------------------------------------
# Disk usage
# --------------------------------------------------

DISK_USAGE="$(
    df -P / |
    awk 'NR==2 {gsub("%", "", $5); print $5}'
)"

if [ "$DISK_USAGE" -ge "$DISK_CRITICAL" ]; then
    critical "Disk usage is ${DISK_USAGE}%"
elif [ "$DISK_USAGE" -ge "$DISK_WARNING" ]; then
    warning "Disk usage is ${DISK_USAGE}%"
else
    ok "Disk usage is ${DISK_USAGE}%"
fi


# --------------------------------------------------
# Inodes
# --------------------------------------------------

INODE_USAGE="$(
    df -Pi / |
    awk 'NR==2 {gsub("%", "", $5); print $5}'
)"

if [ "$INODE_USAGE" -ge "$INODE_CRITICAL" ]; then
    critical "Inode usage is ${INODE_USAGE}%"
elif [ "$INODE_USAGE" -ge "$INODE_WARNING" ]; then
    warning "Inode usage is ${INODE_USAGE}%"
else
    ok "Inode usage is ${INODE_USAGE}%"
fi


# --------------------------------------------------
# Docker containers
# --------------------------------------------------

cd "$PROJECT_DIR" || exit 1

SERVICES=(db backend frontend)
NOTIFICATIONS=false
REDIS_ID=""
BACKEND_ID=""
HEALTHY_APPS=()
ALERT_BATCH=""
if CONFIGURED="$(docker compose config --services 2>/dev/null)" && [ -n "$CONFIGURED" ]; then
    if grep -Eq '^(redis|daphne)$' <<< "$CONFIGURED"; then
        NOTIFICATIONS=true
    fi
else
    # Unknown configuration must not silently disable the public and Docker probes.
    degraded "Cannot determine configured notification services"
    NOTIFICATIONS=true
fi
if [ "$NOTIFICATIONS" = true ]; then
    SERVICES+=(redis daphne)
fi

for SERVICE in "${SERVICES[@]}"; do
    FAILURE=critical
    if [ "$SERVICE" = redis ] || [ "$SERVICE" = daphne ]; then
        FAILURE=degraded
    fi

    CONTAINER_ID="$(docker compose ps -q "$SERVICE" 2>/dev/null)"

    if [ -z "$CONTAINER_ID" ]; then
        "$FAILURE" "Docker service '$SERVICE' does not exist"
        continue
    fi

    RUNNING="$(
        docker inspect \
            --format '{{.State.Running}}' \
            "$CONTAINER_ID" 2>/dev/null
    )"

    if [ "$RUNNING" != "true" ]; then
        "$FAILURE" "Docker service '$SERVICE' is not running"
        continue
    fi

    HEALTH="$(
        docker inspect \
            --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' \
            "$CONTAINER_ID" 2>/dev/null
    )"

    if [ "$SERVICE" = backend ]; then
        BACKEND_ID="$CONTAINER_ID"
    fi
    if [ "$HEALTH" = "healthy" ]; then
        ok "Docker service '$SERVICE' is healthy"
        if [ "$SERVICE" = redis ]; then
            REDIS_ID="$CONTAINER_ID"
        elif [ "$SERVICE" = backend ] || [ "$SERVICE" = daphne ]; then
            HEALTHY_APPS+=("$SERVICE")
        fi
    elif [ "$HEALTH" = "starting" ]; then
        warning "Docker service '$SERVICE' health=starting"
    elif [ "$HEALTH" = "none" ]; then
        warning "Docker service '$SERVICE' has no healthcheck"
    elif [ "$HEALTH" = "unhealthy" ]; then
        "$FAILURE" "Docker service '$SERVICE' health=unhealthy"
    else
        "$FAILURE" "Docker service '$SERVICE' health unavailable"
    fi

done

if [ "$NOTIFICATIONS" = true ]; then
    if REPORT="$(python3 deploy/monitor.py "$BACKEND_ID" "$REDIS_ID" \
            ${HEALTHY_APPS[@]+"${HEALTHY_APPS[@]}"} 2>/dev/null)"; then
        while read -r level message; do
            case "$level" in
                BATCH) ALERT_BATCH="$message" ;;
                OK) ok "$message" ;;
                WARNING) warning "$message" ;;
                DEGRADED) degraded "$message" ;;
                CRITICAL) critical "$message" ;;
                *) warning "Invalid notification monitor result" ;;
            esac
        done <<< "$REPORT"
    else
        warning "Notification monitoring checks could not complete"
    fi
fi


# --------------------------------------------------
# Public application
# --------------------------------------------------

if curl \
    --fail \
    --silent \
    --show-error \
    --max-time 15 \
    https://app.mixity.ru/ \
    >/dev/null 2>&1; then

    ok "Public application is available"

else
    critical "Public application is unavailable"
fi


# --------------------------------------------------
# PostgreSQL backup
# --------------------------------------------------

LATEST_BACKUP="$(
    find "$BACKUP_DIR" \
        -maxdepth 1 \
        -type f \
        -name 'orders_*.dump' \
        -printf '%T@ %p\n' 2>/dev/null |
    sort -nr |
    head -n 1 |
    cut -d' ' -f2-
)"

if [ -z "$LATEST_BACKUP" ]; then

    critical "No PostgreSQL backup found"

else

    BACKUP_AGE_MINUTES=$(( ($(date +%s) - $(stat -c %Y "$LATEST_BACKUP")) / 60 ))

    if [ "$BACKUP_AGE_MINUTES" -gt "$BACKUP_MAX_AGE_MINUTES" ]; then
        critical "Latest PostgreSQL backup is ${BACKUP_AGE_MINUTES} minutes old"
    else
        ok "Latest PostgreSQL backup: $(basename "$LATEST_BACKUP") (${BACKUP_AGE_MINUTES} minutes old)"
    fi

fi

# --------------------------------------------------
# Media backup
# --------------------------------------------------
LATEST_MEDIA_BACKUP="$(
    find "$MEDIA_BACKUP_DIR" \
        -maxdepth 1 \
        -type f \
        -name 'media_*.tar.gz' \
        -printf '%T@ %p\n' 2>/dev/null |
    sort -nr |
    head -n 1 |
    cut -d' ' -f2-
)"

if [ -z "$LATEST_MEDIA_BACKUP" ]; then
    critical "No media backup found"
else
    MEDIA_BACKUP_AGE_MINUTES=$(( ($(date +%s) - $(stat -c %Y "$LATEST_MEDIA_BACKUP")) / 60 ))

    if [ "$MEDIA_BACKUP_AGE_MINUTES" -gt "$BACKUP_MAX_AGE_MINUTES" ]; then
        critical "Latest media backup is ${MEDIA_BACKUP_AGE_MINUTES} minutes old"
    else
        ok "Latest media backup: $(basename "$LATEST_MEDIA_BACKUP") (${MEDIA_BACKUP_AGE_MINUTES} minutes old)"
    fi
fi

echo "========================================"
echo "Warnings: $WARNINGS"
echo "Degraded notifications: $DEGRADED"
echo "Critical: $ERRORS"
echo "========================================"

if [ "$ERRORS" -gt 0 ] || [ "$DEGRADED" -gt 0 ]; then

    ALERT_ENV="/etc/mixity/monitor.env"
    ALERT_SCRIPT="$PROJECT_DIR/scripts/send_alert.py"
    ALERT_SUBJECT="[Mixity CRITICAL] Production monitoring"
    ALERT_SUMMARY="Mixity production monitoring detected critical problems."
    if [ "$ERRORS" -eq 0 ]; then
        ALERT_SUBJECT="[Mixity DEGRADED] Notification delivery"
        ALERT_SUMMARY="Mixity notification delivery is degraded."
    fi

    ALERT_BODY="$(
        cat <<EOF
$ALERT_SUMMARY

Server: $(hostname)
Date: $(date '+%Y-%m-%d %H:%M:%S %Z')

$(printf '%s\n' "${ALERT_LINES[@]}")

Warnings: $WARNINGS
Critical: $ERRORS
EOF
    )"

    if [ -r "$ALERT_ENV" ] && [ -f "$ALERT_SCRIPT" ]; then

        # Keep SMTP settings and any sensitive diagnostics inside the sender.
        if (
            set -a
            # shellcheck disable=SC1090
            source "$ALERT_ENV" || exit 1
            set +a
            printf '%s\n' "$ALERT_BODY" | python3 "$ALERT_SCRIPT" "$ALERT_SUBJECT"
        ) >/dev/null 2>&1; then

            echo "Alert email sent."
            if [ -n "$ALERT_BATCH" ] && ! python3 deploy/monitor.py --ack "$ALERT_BATCH" 2>/dev/null; then
                echo "WARNING: Could not acknowledge notification alerts." >&2
            fi

        else
            echo "WARNING: Failed to send alert email." >&2
        fi

    else
        echo "WARNING: Email alert configuration is unavailable." >&2
    fi

    if [ "$ERRORS" -gt 0 ]; then
        exit 1
    fi
fi

exit 0
