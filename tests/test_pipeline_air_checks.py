"""Check numerical evidence without invoking the solver or loading saved fields."""
import json
from types import SimpleNamespace

import pytest

from nozzle_platform import air_model as air
from nozzle_platform.pipeline_air_checks import load
from nozzle_platform.workflows import sha256


@pytest.fixture
def archive(tmp_path):
    flow = 'a' * 32
    folder = tmp_path / ('flow_' + flow)
    folder.mkdir()
    path = folder / 'report.json'
    history = [
        dict(iteration=i * 25, block_steps=25, block_maximum_residuals={n:.001 for n in air.EQUATIONS},
             relative_mass_imbalance=.006, relative_pressure_drop_change=None if i == 1 else .001)
        for i in range(1, 4)
    ]
    health = folder / 'field_health.json'
    health.write_text('{}')
    hashes = {'final.cas.h5': 'b'*64, 'final.dat.h5': 'c'*64, 'field_health.json': sha256(health)}
    refs = dict(domain_id='d', scheme_id='s', mesh_id='m')
    config = dict(physical_model=air.MODEL, iterations=75)
    report = dict(kind='flow', physical_model=air.MODEL, result_id=flow, fluent_executed=True,
                  **refs, iterations_completed=75, numerical_criteria_met=False, history=history, config=config.copy(),
                  artifact_sha256=hashes, convergence_criteria=air.CRITERIA, convergence_assessment=air.assessment(history),
                  status='iteration_budget_reached')
    row = dict(index=1, flow_id=flow, **refs, iterations=75, numerical_criteria_met=False)
    task = dict(status='completed', config={'flow':config}, cases=[row],
                files=[dict(name='case1_'+name,sha256=digest) for name,digest in hashes.items()])
    opened = []
    def file(key, name):
        opened.append(name)
        src = {'case1_field_health.json':health, 'case1_flow_report.json':path}[name]
        if sha256(src) != next(item['sha256'] for item in task['files'] if item['name']==name):
            raise ValueError('文件哈希改变')
        return src
    store = SimpleNamespace(status=lambda key:task, file=file, workflows=SimpleNamespace(root=tmp_path))
    return store, task, report, path, opened


@pytest.mark.parametrize('registered',[False,True])
def test_load_recomputes_and_returns_original_evidence_without_opening_large_data(archive,registered):
    store,task,report,path,opened=archive
    path.write_text(json.dumps(report))
    if registered:
        task['files'].append(dict(name='case1_flow_report.json',sha256=sha256(path)))
    result=load(store,'job','1')
    assert result['iterations_completed']==75 and result['stop_reason']=='iteration_budget_reached'
    assert result['provenance']==('registered_report' if registered else 'linked_history')
    checked=result['assessment']
    assert not checked['minimum_iterations_met'] and not checked['numerical_criteria_met']
    assert checked['unmet_checks']==['residual:'+n for n in air.EQUATIONS]+['relative_mass_imbalance']
    assert opened==(['case1_flow_report.json'] if registered else [])+['case1_field_health.json']


@pytest.mark.parametrize('fault',['foreign_scheme','altered_conditions','data_hash','false_assessment','missing_batch','registered_hash'])
def test_mismatched_evidence_is_rejected(archive,fault):
    store,task,report,path,_=archive
    if fault=='foreign_scheme':
        report['scheme_id']='different'
    elif fault=='altered_conditions':
        report['config']['iterations']=100
    elif fault=='data_hash':
        report['artifact_sha256']['final.dat.h5']='0'*64
    elif fault=='false_assessment':
        report['convergence_assessment']['consecutive_passing_blocks']=2
    elif fault=='missing_batch':
        report['history'].pop(1)
    else:
        task['files'].append(dict(name='case1_flow_report.json',sha256='0'*64))
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError):
        load(store,'job','1')
