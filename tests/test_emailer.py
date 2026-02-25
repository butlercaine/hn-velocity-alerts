"""Tests for digest emailer composition and queue clearing."""

import json
import smtplib
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from hn_alerts.emailer import format_digest, run_digest, send_digest
from hn_alerts.models import Alert
from hn_alerts.state import StateManager


class TestDigestComposition:
    """Tests for digest email composition."""

    def test_digest_groups_by_trigger_type(self):
        """Queue with 3 score alerts + 2 comment alerts: grouped correctly."""
        now = datetime.now(timezone.utc)
        
        alerts = []
        
        # 3 score alerts
        for i in range(3):
            alerts.append(Alert(
                story_id=1000 + i,
                title=f"Score Alert {i}",
                url=f"https://example.com/score{i}",
                hn_url=f"https://news.ycombinator.com/item?id={1000+i}",
                score=200,
                comments=20,
                score_velocity=150.0 + i * 10,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now - timedelta(hours=i),
            ))
        
        # 2 comment alerts
        for i in range(2):
            alerts.append(Alert(
                story_id=2000 + i,
                title=f"Comment Alert {i}",
                url=f"https://example.com/comment{i}",
                hn_url=f"https://news.ycombinator.com/item?id={2000+i}",
                score=50,
                comments=100,
                score_velocity=25.0,
                comment_velocity=80.0 + i * 5,
                benchmark_at_trigger=50.0,
                trigger_type="comment",
                triggered_at=now - timedelta(hours=i + 3),
            ))
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        # Verify subject
        assert "5 alerts" in subject
        assert "SCORE VELOCITY ALERTS" in body
        assert "COMMENT VELOCITY ALERTS" in body
        
        # Verify score alerts section has 3 entries
        score_section = body.split("=== SCORE VELOCITY ALERTS ===")[1].split("=== COMMENT VELOCITY ALERTS ===")[0]
        assert "Score Alert 0" in score_section
        assert "Score Alert 1" in score_section
        assert "Score Alert 2" in score_section
        
        # Verify comment alerts section has 2 entries
        comment_section = body.split("=== COMMENT VELOCITY ALERTS ===")[1]
        assert "Comment Alert 0" in comment_section
        assert "Comment Alert 1" in comment_section

    def test_digest_caps_at_10_alerts(self):
        """Queue with > 10 alerts: only top 10 by ratio included."""
        now = datetime.now(timezone.utc)
        
        alerts = []
        
        # Create 15 alerts with different ratios
        for i in range(15):
            ratio = 5.0 - (i * 0.2)  # Descending ratios
            alerts.append(Alert(
                story_id=1000 + i,
                title=f"Alert {i} (ratio {ratio:.1f})",
                url=f"https://example.com/{i}",
                hn_url=f"https://news.ycombinator.com/item?id={1000+i}",
                score=100,
                comments=50,
                score_velocity=100.0 * ratio,
                comment_velocity=10.0 * ratio,
                benchmark_at_trigger=100.0,
                trigger_type="score" if i < 8 else "comment",
                triggered_at=now,
            ))
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        # Should cap at 10
        assert "10 alerts" in subject
        
        # Body should not contain alerts beyond top 10
        for i in range(10, 15):
            assert f"Alert {i}" not in body

    def test_digest_empty_queue(self):
        """Empty queue: no email sent, exit cleanly."""
        # format_digest with empty list should still work
        subject, body = format_digest([], "2026-02-17")
        
        assert "0 alerts" in subject
        assert "=== SCORE VELOCITY ALERTS ===" not in body
        assert "=== COMMENT VELOCITY ALERTS ===" not in body

    def test_digest_format_section_headers(self):
        """Verify digest text format: section headers, story entries, footer."""
        now = datetime.now(timezone.utc)
        
        alerts = [
            Alert(
                story_id=12345,
                title="Test Alert Story",
                url="https://example.com/test",
                hn_url="https://news.ycombinator.com/item?id=12345",
                score=300,
                comments=50,
                score_velocity=200.0,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        # Check section header
        assert "=== SCORE VELOCITY ALERTS ===" in body
        
        # Check story entry components
        assert "Test Alert Story" in body
        assert "https://news.ycombinator.com/item?id=12345" in body
        assert "Score: 300" in body
        assert "Comments: 50" in body
        assert "Velocity:" in body
        assert "Benchmark:" in body
        assert "Ratio:" in body
        
        # Check footer
        assert "Generated by HN Velocity Alerts" in body

    def test_digest_sorts_by_ratio_descending(self):
        """Alerts are sorted by velocity ratio descending."""
        now = datetime.now(timezone.utc)
        
        # Create alerts with known ratios
        alerts = [
            Alert(
                story_id=1,
                title="Low Ratio",
                url="https://example.com/low",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=100,
                comments=10,
                score_velocity=110.0,  # 1.1x
                comment_velocity=10.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            ),
            Alert(
                story_id=2,
                title="High Ratio",
                url="https://example.com/high",
                hn_url="https://news.ycombinator.com/item?id=2",
                score=200,
                comments=20,
                score_velocity=300.0,  # 3x
                comment_velocity=20.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            ),
        ]
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        # High ratio should appear first
        high_pos = body.find("High Ratio")
        low_pos = body.find("Low Ratio")
        
        assert high_pos < low_pos


class TestDigestSending:
    """Tests for digest sending and queue clearing."""

    def test_send_digest_success(self):
        """Test successful digest sending."""
        # Mock SMTP
        with patch('smtplib.SMTP') as mock_smtp:
            mock_server = MagicMock()
            mock_smtp.return_value = mock_server
            
            result = send_digest(
                subject="Test Subject",
                body="Test Body",
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_username="user@example.com",
                smtp_password="password",
                recipient="recipient@example.com",
            )
            
            assert result is True
            mock_server.sendmail.assert_called_once()

    def test_send_digest_smtp_failure(self):
        """SMTP failure: queue preserved, error logged."""
        with patch('smtplib.SMTP') as mock_smtp:
            mock_server = MagicMock()
            mock_smtp.return_value = mock_server
            mock_server.sendmail.side_effect = smtplib.SMTPException("Connection refused")
            
            result = send_digest(
                subject="Test Subject",
                body="Test Body",
                smtp_host="smtp.example.com",
                smtp_port=587,
                smtp_username="user@example.com",
                smtp_password="password",
                recipient="recipient@example.com",
            )
            
            assert result is False

    def test_queue_preserved_on_smtp_failure(self):
        """Verify queue is preserved when SMTP fails."""
        # Create temp data dir
        with tempfile.TemporaryDirectory() as tmpdir:
            state_manager = StateManager(Path(tmpdir))
            
            # Add alerts to queue
            now = datetime.now(timezone.utc)
            alert = Alert(
                story_id=1,
                title="Test Alert",
                url="https://example.com/test",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=100,
                comments=10,
                score_velocity=150.0,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            )
            state_manager.save_alert_queue([alert])
            
            # Mock config
            config = MagicMock()
            config.get = MagicMock(side_effect=lambda key, default=None: {
                "email.smtp_host": "smtp.example.com",
                "email.smtp_port": 587,
                "email.recipient": "test@example.com",
            }.get(key, default))
            
            # Mock SMTP to fail
            with patch('hn_alerts.emailer.send_digest', return_value=False):
                logger = MagicMock()
                result = run_digest(config, state_manager, logger)
            
            # Should return False
            assert result is False
            
            # Queue should still contain the alert
            queue = state_manager.load_alert_queue()
            assert len(queue) == 1

    def test_queue_cleared_after_success(self):
        """Verify queue atomically cleared after successful send."""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_manager = StateManager(Path(tmpdir))
            
            # Add alerts to queue
            now = datetime.now(timezone.utc)
            alerts = [
                Alert(
                    story_id=i,
                    title=f"Alert {i}",
                    url=f"https://example.com/{i}",
                    hn_url=f"https://news.ycombinator.com/item?id={i}",
                    score=100,
                    comments=10,
                    score_velocity=150.0,
                    comment_velocity=30.0,
                    benchmark_at_trigger=100.0,
                    trigger_type="score",
                    triggered_at=now,
                )
                for i in range(3)
            ]
            state_manager.save_alert_queue(alerts)
            
            # Verify alerts are there
            assert len(state_manager.load_alert_queue()) == 3
            
            # Mock config
            config = MagicMock()
            config.get = MagicMock(side_effect=lambda key, default=None: {
                "email.smtp_host": "smtp.example.com",
                "email.smtp_port": 587,
                "email.recipient": "test@example.com",
            }.get(key, default))
            
            # Mock successful send at the module level
            with patch('hn_alerts.emailer.send_digest', return_value=True):
                with patch.dict('os.environ', {'SMTP_USERNAME': 'test', 'SMTP_PASSWORD': 'test'}):
                    logger = MagicMock()
                    result = run_digest(config, state_manager, logger)
            
            # Should return True
            assert result is True
            
            # Queue should be empty
            queue = state_manager.load_alert_queue()
            assert len(queue) == 0

    def test_empty_queue_no_email_sent(self):
        """Empty queue: no email sent, exit cleanly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_manager = StateManager(Path(tmpdir))
            
            # Ensure queue is empty
            assert len(state_manager.load_alert_queue()) == 0
            
            # Mock config
            config = MagicMock()
            config.get = MagicMock(side_effect=lambda key, default=None: {
                "email.smtp_host": "smtp.example.com",
                "email.smtp_port": 587,
                "email.recipient": "test@example.com",
            }.get(key, default))
            
            # Run digest with empty queue
            logger = MagicMock()
            result = run_digest(config, state_manager, logger)
            
            # Should return True (no work needed)
            assert result is True
            
            # Should have logged "No alerts to send"
            logger.info.assert_called()
            call_args = str(logger.info.call_args)
            assert "No alerts" in call_args or "0 alerts" in call_args


class TestDigestFormatDetails:
    """Tests for specific digest format details."""

    def test_digest_includes_hn_url(self):
        """Digest includes HN URL for each story."""
        now = datetime.now(timezone.utc)
        
        alerts = [
            Alert(
                story_id=99999,
                title="HN Link Test",
                url="https://example.com/article",
                hn_url="https://news.ycombinator.com/item?id=99999",
                score=200,
                comments=50,
                score_velocity=150.0,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        assert "https://news.ycombinator.com/item?id=99999" in body

    def test_digest_handles_null_url(self):
        """Digest handles stories with null URL (Ask HN)."""
        now = datetime.now(timezone.utc)
        
        alerts = [
            Alert(
                story_id=123,
                title="Ask HN: How to test?",
                url=None,  # No URL
                hn_url="https://news.ycombinator.com/item?id=123",
                score=50,
                comments=20,
                score_velocity=40.0,
                comment_velocity=15.0,
                benchmark_at_trigger=30.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        assert "Ask HN: How to test?" in body
        # Should show N/A for URL
        assert "URL: N/A" in body or "URL: None" in body

    def test_digest_velocity_format(self):
        """Digest velocity is formatted correctly."""
        now = datetime.now(timezone.utc)
        
        # Test score velocity format
        score_alerts = [
            Alert(
                story_id=1,
                title="Score Velocity Format",
                url="https://example.com",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=100,
                comments=10,
                score_velocity=123.456,
                comment_velocity=67.89,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(score_alerts, "2026-02-17")
        
        # Should be formatted to 1 decimal place
        assert "123.5" in body
        
        # Test comment velocity format
        comment_alerts = [
            Alert(
                story_id=2,
                title="Comment Velocity Format",
                url="https://example.com",
                hn_url="https://news.ycombinator.com/item?id=2",
                score=100,
                comments=10,
                score_velocity=123.456,
                comment_velocity=67.89,
                benchmark_at_trigger=100.0,
                trigger_type="comment",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(comment_alerts, "2026-02-17")
        
        assert "67.9" in body

    def test_digest_ratio_calculation(self):
        """Digest correctly calculates velocity/benchmark ratio."""
        now = datetime.now(timezone.utc)
        
        alerts = [
            Alert(
                story_id=1,
                title="Ratio Test",
                url="https://example.com",
                hn_url="https://news.ycombinator.com/item?id=1",
                score=300,
                comments=30,
                score_velocity=300.0,
                comment_velocity=30.0,
                benchmark_at_trigger=100.0,
                trigger_type="score",
                triggered_at=now,
            )
        ]
        
        subject, body = format_digest(alerts, "2026-02-17")
        
        # Ratio should be 3.0x
        assert "3.00x" in body or "Ratio: 3.0" in body
