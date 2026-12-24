"""Tests for SessionFactory."""

from unittest.mock import MagicMock, patch

import pytest
from neo4j import NotificationDisabledClassification

from dockb.infrastructure.neo4j.session_factory import Neo4jLimits, SessionFactory


class TestSessionFactoryCreate:  # pylint: disable=too-few-public-methods
    def test_creates_driver_with_uri_and_auth(self):
        with patch("dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver") as mock_driver:
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test")
            mock_driver.assert_called_once_with(
                "bolt://localhost:7687",
                auth=("neo4j", "test"),
                notifications_disabled_classifications=[NotificationDisabledClassification.UNRECOGNIZED],
                max_connection_pool_size=100,
                connection_acquisition_timeout=5.0,
            )
            factory.close()

    def test_passes_its_limits_to_the_driver(self):
        limits = Neo4jLimits(max_connections=7, connection_wait_seconds=1.5)
        with patch("dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver") as mock_driver:
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test", limits=limits)
            assert mock_driver.call_args.kwargs["max_connection_pool_size"] == 7
            assert mock_driver.call_args.kwargs["connection_acquisition_timeout"] == 1.5
            assert factory.limits is limits
            factory.close()


class TestNeo4jLimits:
    def test_defaults_when_the_environment_sets_nothing(self):
        assert Neo4jLimits.from_env({"NEO4J_MAX_CONNECTIONS": ""}) == Neo4jLimits(
            max_connections=100, connection_wait_seconds=5.0, transaction_seconds=60.0
        )

    def test_reads_each_limit(self):
        environment = {
            "NEO4J_MAX_CONNECTIONS": "20",
            "NEO4J_CONNECTION_WAIT_SECONDS": "2.5",
            "NEO4J_TRANSACTION_SECONDS": "30",
        }
        assert Neo4jLimits.from_env(environment) == Neo4jLimits(20, 2.5, 30.0)

    @pytest.mark.parametrize("name", ["NEO4J_MAX_CONNECTIONS", "NEO4J_CONNECTION_WAIT_SECONDS", "NEO4J_TRANSACTION_SECONDS"])
    @pytest.mark.parametrize("value", ["0", "-1", "many", "nan"])
    def test_refuses_a_value_that_is_no_limit(self, name, value):
        with pytest.raises(ValueError, match=name):
            Neo4jLimits.from_env({name: value})


class TestSessionFactorySession:
    def test_session_context_manager_yields_session(self):
        mock_driver = MagicMock()
        mock_session = MagicMock()
        mock_driver.session.return_value.__enter__.return_value = mock_session

        with patch(
            "dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver",
            return_value=mock_driver,
        ):
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test")
            with factory.session() as session:
                assert session is mock_session

            factory.close()

    def test_session_context_manager_enters_and_exits(self):
        mock_driver = MagicMock()
        mock_context = MagicMock()
        mock_driver.session.return_value = mock_context

        with patch(
            "dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver",
            return_value=mock_driver,
        ):
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test")
            with factory.session():
                pass

            mock_driver.session.assert_called_once_with()
            mock_context.__enter__.assert_called_once()
            mock_context.__exit__.assert_called_once()
            factory.close()


class TestSessionFactoryClose:
    def test_close_closes_driver(self):
        mock_driver = MagicMock()

        with patch(
            "dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver",
            return_value=mock_driver,
        ):
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test")
            factory.close()
            mock_driver.close.assert_called_once()

    def test_close_is_idempotent(self):
        mock_driver = MagicMock()

        with patch(
            "dockb.infrastructure.neo4j.session_factory.GraphDatabase.driver",
            return_value=mock_driver,
        ):
            factory = SessionFactory("bolt://localhost:7687", user="neo4j", password="test")
            factory.close()
            factory.close()
            mock_driver.close.assert_called_once()
