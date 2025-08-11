import json
import logging
from typing import Optional, List

import requests
from open_webui.config import WEBUI_FAVICON_URL
from open_webui.env import SRC_LOG_LEVELS, VERSION
from open_webui.internal.db import get_db
from open_webui.utils.webhook_events import WebhookEvent, is_valid_event

log = logging.getLogger(__name__)
log.setLevel(SRC_LOG_LEVELS["WEBHOOK"])


def post_webhook(name: str, url: str, message: str, event_data: dict) -> bool:
    """Post webhook to a single URL - legacy function for backward compatibility"""
    try:
        log.debug(f"post_webhook: {url}, {message}, {event_data}")
        payload = {}

        # Slack and Google Chat Webhooks
        if "https://hooks.slack.com" in url or "https://chat.googleapis.com" in url:
            payload["text"] = message
        # Discord Webhooks
        elif "https://discord.com/api/webhooks" in url:
            payload["content"] = (
                message
                if len(message) < 2000
                else f"{message[: 2000 - 20]}... (truncated)"
            )
        # Microsoft Teams Webhooks
        elif "webhook.office.com" in url:
            action = event_data.get("action", "undefined")
            facts = [
                {"name": name, "value": value}
                for name, value in json.loads(event_data.get("user", {})).items()
            ]
            payload = {
                "@type": "MessageCard",
                "@context": "http://schema.org/extensions",
                "themeColor": "0076D7",
                "summary": message,
                "sections": [
                    {
                        "activityTitle": message,
                        "activitySubtitle": f"{name} ({VERSION}) - {action}",
                        "activityImage": WEBUI_FAVICON_URL,
                        "facts": facts,
                        "markdown": True,
                    }
                ],
            }
        # Default Payload
        else:
            payload = {**event_data}

        log.debug(f"payload: {payload}")
        r = requests.post(url, json=payload)
        r.raise_for_status()
        log.debug(f"r.text: {r.text}")
        return True
    except Exception as e:
        log.exception(e)
        return False


def trigger_webhooks(
    event_type: str, message: str, event_data: dict, user_id: Optional[str] = None
) -> List[bool]:
    """
    Trigger webhooks for a specific event type

    Args:
        event_type: The webhook event type (from WebhookEvent enum)
        message: Human readable message for the event
        event_data: Data payload for the event
        user_id: Optional user ID for user-specific webhooks

    Returns:
        List of boolean results for each webhook triggered
    """
    if not is_valid_event(event_type):
        log.error(f"Invalid webhook event type: {event_type}")
        return []

    try:
        # Import here to avoid circular imports
        from open_webui.models.webhooks import WebhookConfigs

        db = next(get_db())
        webhook_configs = WebhookConfigs(db)

        # Get matching webhook configurations
        configs = webhook_configs.get_webhook_configs_for_event(event_type, user_id)

        if not configs:
            log.debug(f"No webhook configurations found for event: {event_type}")
            return []

        results = []

        # Add event type to event data
        enhanced_event_data = {
            **event_data,
            "event_type": event_type,
            "timestamp": event_data.get("timestamp", int(__import__("time").time())),
            "version": VERSION,
        }

        for config in configs:
            log.debug(f"Triggering webhook: {config.name} for event: {event_type}")
            result = post_webhook(
                name=config.name,
                url=config.url,
                message=message,
                event_data=enhanced_event_data,
            )
            results.append(result)

            if result:
                log.info(
                    f"Successfully triggered webhook '{config.name}' for event '{event_type}'"
                )
            else:
                log.error(
                    f"Failed to trigger webhook '{config.name}' for event '{event_type}'"
                )

        return results

    except Exception as e:
        log.exception(f"Error triggering webhooks for event {event_type}: {e}")
        return []


def migrate_legacy_webhooks():
    """
    Migrate existing webhook configurations to the new system
    This function should be called during application startup
    """
    try:
        from open_webui.models.webhooks import WebhookConfigs
        from open_webui.config import WEBHOOK_URL
        from open_webui.models.users import Users
        import uuid

        db = next(get_db())
        webhook_configs = WebhookConfigs(db)
        users = Users(db)

        # Check if migration has already been done
        existing_configs = webhook_configs.get_webhook_configs()
        if existing_configs:
            log.info("Webhook migration already completed, skipping")
            return

        # Migrate global webhook URL if it exists
        if WEBHOOK_URL and WEBHOOK_URL.strip():
            webhook_id = str(uuid.uuid4())
            webhook_configs.insert_new_webhook_config(
                id=webhook_id,
                name="Legacy Global Webhook",
                url=WEBHOOK_URL,
                events=[
                    event.value for event in WebhookEvent
                ],  # All events for backward compatibility
                user_id=None,
                enabled=True,
            )
            log.info(f"Migrated global webhook URL to new system: {WEBHOOK_URL}")

        # Migrate user-specific webhook URLs
        all_users = users.get_users()
        for user in all_users:
            user_webhook_url = users.get_user_webhook_url_by_id(user.id)
            if user_webhook_url and user_webhook_url.strip():
                webhook_id = str(uuid.uuid4())
                webhook_configs.insert_new_webhook_config(
                    id=webhook_id,
                    name=f"Legacy Webhook - {user.name}",
                    url=user_webhook_url,
                    events=[
                        event.value for event in WebhookEvent
                    ],  # All events for backward compatibility
                    user_id=user.id,
                    enabled=True,
                )
                log.info(
                    f"Migrated user webhook URL for {user.name}: {user_webhook_url}"
                )

        log.info("Webhook migration completed successfully")

    except Exception as e:
        log.exception(f"Error during webhook migration: {e}")


def cleanup_legacy_webhooks():
    """
    Clean up legacy webhook configurations after successful migration
    This should be called after confirming the new system is working
    """
    try:
        # This function would clean up the old webhook configurations
        # For now, we'll keep them for backward compatibility
        pass
    except Exception as e:
        log.exception(f"Error during webhook cleanup: {e}")
