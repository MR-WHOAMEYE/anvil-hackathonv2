"""
NEXUS — Real Slack notification tools.

Posts actual messages to real Slack channels via webhooks and Bot API.
Zero mocks.
"""

from __future__ import annotations

import os
from typing import Optional

from slack_sdk import WebClient
from slack_sdk.webhook import WebhookClient
from slack_sdk.errors import SlackApiError

from nexus.config import get_settings
from nexus.tracing.structured_logger import get_logger

logger = get_logger("slack_tools")


class SlackTools:
    """Real Slack integration for NEXUS notifications."""

    def __init__(self):
        settings = get_settings()
        self.bot_client = WebClient(token=settings.slack_bot_token) if settings.slack_bot_token else None

    def post_pr_notification(
        self,
        webhook_url: Optional[str],
        repo_name: str,
        job_type: str,
        pr_url: str,
        pr_number: int,
        confidence: float,
        sandbox_passed: bool,
        branch_name: str,
        screenshot_path: Optional[str] = None,
    ) -> Optional[str]:
        """
        Post a REAL PR notification to Slack.
        Uses per-repo webhook URL if configured, otherwise skips silently.
        Returns the message timestamp if sent.
        """
        if not webhook_url:
            logger.info("slack_skip", reason="no_webhook_configured", repo=repo_name)
            return None

        sandbox_emoji = "✅ Passed" if sandbox_passed else "❌ Failed"
        confidence_pct = round(confidence * 100) if confidence else 0

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "🤖 NEXUS Autonomous Engineer", "emoji": True},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*New PR Opened: {repo_name}*",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Type:* {job_type.replace('_', ' ').title()}"},
                    {"type": "mrkdwn", "text": f"*Confidence:* {confidence_pct}%"},
                    {"type": "mrkdwn", "text": f"*Sandbox:* {sandbox_emoji}"},
                    {"type": "mrkdwn", "text": f"*Branch:* `{branch_name}`"},
                ],
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "View PR on GitHub"},
                        "url": pr_url,
                        "style": "primary",
                    }
                ],
            },
        ]

        try:
            webhook = WebhookClient(webhook_url)
            response = webhook.send(
                text=f"NEXUS: New PR for {repo_name} — {sandbox_emoji}",
                blocks=blocks,
            )
            logger.info("slack_sent", repo=repo_name, status=response.status_code)

            # Upload screenshot if available
            if screenshot_path and os.path.exists(screenshot_path) and self.bot_client:
                try:
                    self.bot_client.files_upload_v2(
                        file=screenshot_path,
                        title=f"Sandbox result — {repo_name}",
                        initial_comment=f"Sandbox screenshot for PR #{pr_number}",
                    )
                except SlackApiError as e:
                    logger.warning("slack_screenshot_failed", error=str(e))

            return str(response.status_code)

        except Exception as e:
            logger.error("slack_send_failed", repo=repo_name, error=str(e))
            return None

    def post_escalation(
        self,
        webhook_url: Optional[str],
        repo_name: str,
        job_id: str,
        reason: str,
    ) -> None:
        """Post an escalation notice when NEXUS can't auto-fix."""
        if not webhook_url:
            return

        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": "⚠️ NEXUS — Escalation Required", "emoji": True},
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*Repo:* {repo_name}\n"
                        f"*Job:* `{job_id}`\n"
                        f"*Reason:* {reason}\n\n"
                        "A human engineer should investigate this issue."
                    ),
                },
            },
        ]

        try:
            webhook = WebhookClient(webhook_url)
            webhook.send(text=f"NEXUS escalation for {repo_name}", blocks=blocks)
        except Exception as e:
            logger.error("slack_escalation_failed", error=str(e))
