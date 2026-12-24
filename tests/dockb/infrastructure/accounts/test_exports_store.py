"""Tests for the export templates and contact details AccountStore keeps."""

from __future__ import annotations

import json
import sqlite3

import pytest

from dockb.exceptions import DuplicateTemplateNameError
from dockb.export.contact import ContactDetails
from dockb.export.template_settings import TemplateSettings
from dockb.infrastructure.accounts.exports import StoredTemplate
from dockb.infrastructure.accounts.store import _SCHEMA_VERSION, AccountStore

_MINE = StoredTemplate("t1", "Penguin", '{"body": {}}')
_CONTACT = ContactDetails("Ann Berg", "1 Road\nTown", "ann@example.com", "555")


def _open_store(tmp_path) -> AccountStore:
    return AccountStore(base_dir=tmp_path, secret="test-secret-key")


@pytest.fixture(name="store")
def fixture_store(tmp_path) -> AccountStore:
    store = _open_store(tmp_path)
    store.create_user("abby", email=None, display_name=None)
    store.create_user("bob", email=None, display_name=None)
    return store


@pytest.fixture(name="abby")
def fixture_abby(store) -> str:
    return store.get_user("abby")["id"]


@pytest.fixture(name="bob")
def fixture_bob(store) -> str:
    return store.get_user("bob")["id"]


def test_templates_read_back_by_name_ignoring_case(store, abby) -> None:
    for template in (_MINE, StoredTemplate("t2", "atlantic", "{}"), StoredTemplate("t3", "Zebra", "{}")):
        store.add_export_template(abby, template)

    assert [template.name for template in store.list_export_templates(abby)] == ["atlantic", "Penguin", "Zebra"]
    assert store.get_export_template(abby, "t1") == _MINE


def test_another_accounts_template_can_be_neither_read_nor_changed(store, abby, bob) -> None:
    store.add_export_template(abby, _MINE)

    assert not store.list_export_templates(bob)
    assert store.get_export_template(bob, "t1") is None
    assert not store.replace_export_template(bob, StoredTemplate("t1", "Stolen", "{}"))
    assert not store.delete_export_template(bob, "t1")
    assert store.get_export_template(abby, "t1") == _MINE


def test_a_name_is_unique_within_its_account_ignoring_case(store, abby, bob) -> None:
    store.add_export_template(abby, _MINE)
    store.add_export_template(abby, StoredTemplate("t2", "Straße", "{}"))
    store.add_export_template(bob, StoredTemplate("t3", "penguin", "{}"))

    with pytest.raises(DuplicateTemplateNameError):
        store.add_export_template(abby, StoredTemplate("t4", "PENGUIN", "{}"))
    with pytest.raises(DuplicateTemplateNameError):
        store.replace_export_template(abby, StoredTemplate("t1", "STRASSE", "{}"))


def test_a_template_can_be_renamed_and_changed(store, abby) -> None:
    store.add_export_template(abby, _MINE)

    assert store.replace_export_template(abby, StoredTemplate("t1", "PENGUIN", '{"body": {"size_pt": 11}}'))
    assert store.get_export_template(abby, "t1") == StoredTemplate("t1", "PENGUIN", '{"body": {"size_pt": 11}}')


def test_contact_details_start_empty_and_are_replaced_whole(store, abby, bob) -> None:
    assert store.get_contact_details(abby) == ContactDetails()

    store.set_contact_details(abby, _CONTACT)
    assert store.get_contact_details(abby) == _CONTACT
    store.set_contact_details(abby, ContactDetails(phone="556"))
    assert store.get_contact_details(abby) == ContactDetails(phone="556")
    assert store.get_contact_details(bob) == ContactDetails()


def test_contact_details_do_not_show_in_a_log() -> None:
    assert not any(detail in repr(_CONTACT) for detail in ("Ann", "Road", "ann@", "555"))


def test_a_template_the_account_does_not_have_is_not_recorded_as_the_last_one(store, abby, bob) -> None:
    store.add_export_template(abby, _MINE)

    store.set_last_export_template(bob, "d1", "t1")
    store.set_last_export_template(abby, "d1", "gone")

    assert store.get_last_export_template(bob, "d1") is None
    assert store.get_last_export_template(abby, "d1") is None


def test_the_last_template_is_kept_for_each_document_and_goes_with_the_template(store, abby) -> None:
    store.add_export_template(abby, _MINE)
    store.add_export_template(abby, StoredTemplate("t2", "Other", "{}"))
    store.set_last_export_template(abby, "d1", "t1")
    store.set_last_export_template(abby, "d1", "t2")
    store.set_last_export_template(abby, "d2", "t1")

    assert (store.get_last_export_template(abby, "d1"), store.get_last_export_template(abby, "d2")) == ("t2", "t1")
    assert store.delete_export_template(abby, "t2")
    assert store.get_last_export_template(abby, "d1") is None
    store.forget_last_export_template("d2")
    assert store.get_last_export_template(abby, "d2") is None


def test_everything_goes_with_the_account(store, abby, tmp_path) -> None:
    store.add_export_template(abby, _MINE)
    store.set_contact_details(abby, _CONTACT)
    store.set_last_export_template(abby, "d1", "t1")

    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("DELETE FROM users WHERE id = ?", (abby,))
        connection.commit()
        for table in ("export_templates", "contact_details", "last_export_templates"):
            assert connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    finally:
        connection.close()


def test_a_database_from_before_exports_gains_the_tables_and_keeps_its_accounts(abby, tmp_path) -> None:
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        for table in ("last_export_templates", "contact_details", "export_templates"):
            connection.execute(f"DROP TABLE {table}")
        connection.execute("PRAGMA user_version = 15")
        connection.commit()
    finally:
        connection.close()

    migrated = _open_store(tmp_path)
    migrated.add_export_template(abby, _MINE)

    assert migrated.list_export_templates(abby) == [_MINE]
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == _SCHEMA_VERSION
    finally:
        connection.close()


def test_a_template_with_a_spacing_for_each_kind_of_paragraph_keeps_the_bodys(store, abby, tmp_path) -> None:
    exact = {"kind": "exact", "value": 15}
    old = {"body": {"size_pt": 11, "line_spacing": exact}, "first_paragraph": {"line_spacing": {"kind": "multiple", "value": 2}}}
    store.add_export_template(abby, StoredTemplate("t1", "Novel", json.dumps(old)))
    store.add_export_template(abby, StoredTemplate("t2", "Plain", "{}"))
    connection = sqlite3.connect(tmp_path / "dockb_app.db")
    try:
        connection.execute("PRAGMA user_version = 16")
        connection.commit()
    finally:
        connection.close()

    novel, plain = (json.loads(template.settings) for template in _open_store(tmp_path).list_export_templates(abby))

    assert novel == {"body": {"size_pt": 11}, "first_paragraph": {}, "line_spacing": exact}
    assert plain == {"line_spacing": {"kind": "multiple", "value": 2}}
    assert TemplateSettings.model_validate(novel).line_spacing.value == 15
