"""Original-authorization progress through real publication and delegate entries.

The independent reviewer signature and OS identity are controlled test
boundaries. This does not prove initial isolation or full ST-003 completion.
"""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
import test_ua_node_delegation as fixture
from server.coordination import initialize
from server.pc10_host_primitives import source_digest
from server.ua_node_delegation import (
    REQUEST_SCHEMA, SERVICE_SCHEMA, advance_project_publication, grant_statement,
    publish_immutable_request, run_delegate_request,
)
from server.ua_production_host import signed_project_authority
from server.ua_case_cycle import project_grant


class PublicationProgressHarness:
    def __init__(self):
        f = self.f = fixture.NodeDelegationTests('test_producer_and_existing_consumers_preserve_first_and_resource')
        try:
            f.setUp()
            self.setup()
        except BaseException:
            f.doCleanups()
            raise

    def setup(self):
        f = self.f
        self.publication = f.root / 'publications'; self.publication.mkdir()
        self.inbox = f.root / 'inbox'; self.inbox.mkdir()
        private = f.root / 'delegate-private'; private.mkdir()
        key = private / 'delegate.key'
        key.write_bytes(f.keys['node_delegate'].private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
        f.node['publication_root'] = str(self.publication); f.install_node()
        f.config.update(source_sha256=source_digest(), resource_receipt={}, project_grant_receipt={})
        self.service = f.write('service.json', dict(schema=SERVICE_SCHEMA, administrator_sid=fixture.ADMIN,
            node_delegation=f.config['node_delegation'], project_grant_trust=f.config['project_grant_trust'],
            recovery_trust=f.config['recovery_trust'], roots=[str(f.output)], key_path=str(key),
            publication_root=str(self.publication), source_sha256=f.config['source_sha256'],
            request_root=str(self.inbox)))
        self.config = f.write('initial.json', f.config)
        self.ledger = f.controller / 'coordinator.sqlite'; initialize(self.ledger, 'resource', [f.output])
        self.ledger_bytes = self.ledger.read_bytes()
        resource = self.advance(purpose='RESOURCE')
        assert resource['status'] == 'AWAITING_DELEGATE'
        f.config['resource_receipt'] = self.run(resource['reference'])['reference']
        self.config = f.write('resource-bound.json', f.config)
        self.target = None
        self.bootstrap = dict(path=str(f.root / 'retired-bootstrap.json'), sha256='a'*64)
        self.reviews = f.root / 'review-requests'; self.reviews.mkdir()

    def advance(self, purpose='UA_PROJECT_GRANT', **kwargs):
        return advance_project_publication(self.service, self.config, fixture.ADMIN,
            purpose=purpose, index_sha256=fixture.I, protect=self.f.protect,
            now_ns=lambda: self.f.now, **kwargs)

    def run(self, request):
        with patch('server.ua_node_delegation.local_process_identity', return_value=self.f.identity):
            return run_delegate_request(self.service, request, fixture.ADMIN,
                protect=self.f.protect, now_ns=lambda: self.f.now)

    def issue(self, valid=True):
        # Controlled independent reviewer, not a preseeded grant. The actual
        # delegate authenticates both identities and publishes original bytes.
        f = self.f
        statement = grant_statement(f.config, fixture.ADMIN, fixture.I)
        review = f.sign('independent_reviewer' if valid else 'node_delegate', statement)
        review_ref = f.write('review.json', review)
        request = publish_immutable_request(self.inbox, dict(schema=REQUEST_SCHEMA,
            host_config=self.config, purpose='UA_PROJECT_GRANT', index_sha256=fixture.I,
            review=review_ref, live_authority=None), fixture.ADMIN, protect=f.protect)
        self.ref = self.run(request)['reference']
        self.target = Path(self.ref['path'])
        self.archive = self.publication / '.original-publications' / self.target.name
        self.original = self.target.read_bytes()
        Path(review_ref['path']).unlink()

    def observe(self):
        # The ordinary production API, not an explicit restore-only call.
        return self.advance(review_bootstrap=self.bootstrap, review_request_root=self.reviews)

    def verify(self):
        f = self.f
        config = dict(f.config, project_grant_receipt=self.ref)
        assert signed_project_authority(config, f.base(), fixture.ADMIN, [f.output],
            now_ns=lambda: f.now, protect=f.protect).verify('ua_project_grant', project_grant(f.project))
        assert self.target.read_bytes() == self.original
        assert not list(self.reviews.iterdir())
        assert self.ledger.read_bytes() == self.ledger_bytes
        assert not Path(f.project['cases'][0]['clock_path']).exists()

    def close(self):
        self.f.doCleanups()


@pytest.fixture
def publication():
    h = PublicationProgressHarness()
    try:
        yield h
    finally:
        h.close()


def test_lawful_publication_progress_without_retired_role(publication):
    h = publication
    h.issue()
    with patch('server.ua_node_delegation.issue_delegated_packet', side_effect=AssertionError('no new grant')), \
         patch('server.ua_gateway_bootstrap._review_lane', side_effect=AssertionError('no retired role')):
        assert h.observe()['reference'] == h.ref
        h.target.unlink()
        first = h.observe()
        assert first['status'] == 'AWAITING_DELEGATE'
        assert h.observe() == first
        assert json.loads(Path(first['reference']['path']).read_bytes())['review'] is None
        # Lost response: process the same immutable request again.
        assert h.run(first['reference'])['reference'] == h.ref
        assert h.run(first['reference'])['reference'] == h.ref
        assert h.observe()['reference'] == h.ref
        h.verify()
        h.target.unlink(); h.archive.unlink()
        with pytest.raises(PermissionError, match='original signed publication unavailable'):
            h.run(first['reference'])
        assert not h.target.exists() and not h.archive.exists()


def test_no_original_and_wrong_reviewer_cannot_publish(publication):
    h = publication
    with pytest.raises(PermissionError):
        h.advance()
    with pytest.raises(PermissionError):
        h.issue(valid=False)
    assert not list(h.publication.glob('*-ua_project_grant.json'))
    assert h.ledger.read_bytes() == h.ledger_bytes


def test_conflicting_original_cannot_advance(publication):
    h = publication; h.issue()
    packet = json.loads(h.original)
    packet['review']['signature'] = packet['approval']['signature']
    from server.historical_evidence import canonical
    h.archive.write_bytes(canonical(packet))
    with pytest.raises(PermissionError):
        h.observe()
    assert h.target.read_bytes() == h.original
    assert h.archive.read_bytes() != h.original


def test_identical_forged_copies_cannot_advance(publication):
    h = publication; h.issue()
    packet = json.loads(h.original)
    packet['review']['signature'] = packet['approval']['signature']
    from server.historical_evidence import canonical
    forged = canonical(packet)
    h.target.write_bytes(forged); h.archive.write_bytes(forged)
    with pytest.raises(PermissionError):
        h.observe()
    assert h.target.read_bytes() == h.archive.read_bytes() == forged


def test_observed_original_loss_is_not_first(publication):
    h = publication; h.issue()
    from server import ua_node_delegation as node
    read_original = node._read_original_publication
    def lost_reply(target, archive, *args):
        if target == h.target:
            target.unlink(); archive.unlink()
        return read_original(target, archive, *args)
    with patch.object(node, '_read_original_publication', side_effect=lost_reply):
        with pytest.raises(PermissionError, match='observed original signed publication disappeared'):
            h.advance(original_only=True)
    assert not h.target.exists() and not h.archive.exists()
