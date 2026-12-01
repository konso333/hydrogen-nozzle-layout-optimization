"""The project package takes checked geometry and settings to an empty installation."""
import copy
import hashlib
import json

import pytest

from nozzle_platform.geometry_records import canonical, digest
from nozzle_platform.projects import ProjectStore
from tests.test_geometry_transfer import exported, package_files, repack, stores
from tests.test_pipelines import request
from tests.test_platform import call, server


@pytest.fixture
def transfer(stores):
    source, target = stores
    _, _, scheme = exported(source, axis='z', origin=[0, 1, 2])
    source_store = ProjectStore(source.root.parent / 'projects', source)
    target_store = ProjectStore(target.root.parent / 'projects', target)
    config = request()
    config['design'] = copy.deepcopy(scheme['request'])
    config['comparison'] = dict(basis='same-heat', cases=[dict(N=3, family='ring')],
                                fuel_lhv_MJ_kg=120., fuel_heat_input_kW=.2)
    config['section'] = dict(axis='x', position_mm=1.75)
    project = source_store.save(dict(name='迁移项目', scheme_id=scheme['scheme_id'], request=config))['project']
    key = project['project_id']
    result = source_store.export(key)
    path = source.designs.downloads[result['download_url'].rsplit('/', 1)[1]]
    return source_store, target_store, key, path.read_bytes()


def test_roundtrip_preserves_record_and_original_parameters(transfer):
    source, target, key, raw = transfer
    expected = source.read(key)
    assert not target.geometry.designs.models.catalog()
    imported = target.import_package(raw)
    assert not imported['already_saved'] and imported['project']['project_id'] == key
    assert target.read(key) == expected
    restored = target.load(key)
    assert restored['scheme'] == expected[2]
    assert restored['model']['axis'] == 'z' and restored['model']['origin_input_mm'] == [0, 1, 2]
    assert restored['request'] == dict(expected[1]['request'], selected_scheme_id=expected[2]['scheme_id'])
    assert not restored['request']['domain']['template_confirmed'] and not restored['solver_started']
    assert target.import_package(raw)['already_saved']
    assert target.catalog()['total_records'] == 1


@pytest.mark.parametrize('fault', ['record_hash', 'wrong_geometry', 'stale_design', 'confirmed',
                                   'missing_member', 'oversize', 'unknown_file', 'broken_source'])
def test_invalid_package_leaves_empty_installation_untouched(transfer, fault):
    _, target, _, raw = transfer
    files = package_files(raw)
    if fault == 'record_hash':
        files['project.json'] += b' '
    elif fault == 'missing_member':
        files.pop('project.json')
    elif fault == 'oversize':
        files['record.json'] = b' ' * 4097
    elif fault == 'unknown_file':
        files['../settings.json'] = b'{}'
    elif fault == 'broken_source':
        files['single_nozzle.step'] += b'changed'
    else:
        doc = json.loads(files['project.json'])
        if fault == 'wrong_geometry':
            doc['geometry_entry_id'] = '0' * 64
        elif fault == 'stale_design':
            doc['request']['design']['N'] += 1
        else:
            doc['request']['domain']['template_confirmed'] = True
        files['project.json'] = canonical(doc).encode()
        meta = json.loads(files['record.json'])
        meta.update(project_id=digest(doc), document_sha256=hashlib.sha256(files['project.json']).hexdigest())
        files['record.json'] = canonical(meta).encode()
    with pytest.raises(ValueError):
        target.import_package(repack(files))
    assert target.catalog()['total_records'] == 0
    assert target.geometry.catalog()['total_records'] == 0
    assert not target.geometry.designs.models.catalog()


def test_geometry_and_project_imports_reject_wrong_package_type(transfer):
    _, target, _, package = transfer
    with pytest.raises(ValueError, match='清单'):
        target.geometry.import_package(package)
    files = package_files(package)
    files.pop('project.json')
    files.pop('record.json')
    with pytest.raises(ValueError, match='清单'):
        target.import_package(repack(files))


def test_http_import_export_workflow_and_guards(transfer, server):
    _, target, key, raw = transfer
    server.projects = target
    server.designs = target.geometry.designs
    origin = f'http://127.0.0.1:{server.server_port}'
    headers = {'Origin': origin, 'Content-Type': 'application/zip'}
    assert call(server, 'POST', '/api/project-import', raw, {})[0] == 403
    assert call(server, 'POST', '/api/project-import', raw, dict(headers, **{'Content-Type': 'text/plain'}))[0] == 400
    server.workflows.reservation = 'synthetic-held-task'
    assert call(server, 'POST', '/api/project-import', raw, headers)[0] == 400
    server.workflows.reservation = None
    status, content, _ = call(server, 'POST', '/api/project-import', raw, headers)
    assert status == 200 and json.loads(content)['project']['project_id'] == key
    status, content, _ = call(server, 'POST', '/api/project-export', json.dumps(dict(project_id=key)).encode(),
                              dict(headers, **{'Content-Type': 'application/json'}))
    assert status == 200
    status, data, _ = call(server, 'GET', json.loads(content)['download_url'])
    assert status == 200 and package_files(data) == package_files(raw)
    assert not server.pipelines.folders and not server.workflows.active
