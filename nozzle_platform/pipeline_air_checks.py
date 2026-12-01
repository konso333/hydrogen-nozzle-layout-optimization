"""Read and verify saved air convergence evidence for one pipeline case."""
import json
import math
import re

from nozzle_platform import air_model as air

MAX_REPORT_BYTES = 4 * 1024 * 1024


def _assessment(report):
    history = report.get('history')
    if not isinstance(history, list) or not 1 <= len(history) <= 20:
        raise ValueError('空气冷流报告缺少完整批次历史。')
    previous = 0
    for index, block in enumerate(history):
        step_count = block['block_steps']
        iteration = block['iteration']
        if (type(step_count) is not int or type(iteration) is not int or not 1 <= step_count <= 25
                or (index < len(history) - 1 and step_count != 25) or iteration != previous + step_count):
            raise ValueError('空气冷流报告的批次步数不连续。')
        previous = iteration
        residuals = block['block_maximum_residuals']
        if not isinstance(residuals, dict) or set(residuals) != set(air.EQUATIONS):
            raise ValueError('空气冷流报告缺少逐批次残差。')
        values = [*residuals.values(), block['relative_mass_imbalance']]
        pressure_change = block['relative_pressure_drop_change']
        if pressure_change is not None:
            values.append(pressure_change)
        if any(type(value) not in (float, int) or not math.isfinite(value) or value < 0 for value in values):
            raise ValueError('空气冷流报告包含无效判定指标。')
    checked = air.assessment(history)
    if (report.get('convergence_criteria') != air.CRITERIA or report.get('convergence_assessment') != checked
            or previous != report.get('iterations_completed') or previous > 500
            or report.get('numerical_criteria_met') is not checked['numerical_criteria_met']):
        raise ValueError('批次记录与保存的收敛判定不一致。')
    return checked


def load(store, key, index):
    task = store.status(key)
    if task['status'] in {'queued', 'running'}:
        raise ValueError('请等待任务结束后读取收敛判定。')
    if index not in {'1', '2', '3'}:
        raise ValueError('方案编号无效。')
    row = next((case for case in task['cases'] if case['index'] == int(index)), None)
    if not row or task['config']['flow'].get('physical_model') != air.MODEL:
        raise ValueError('该方案没有定温空气冷流判定。')
    flow_id = row.get('flow_id')
    if not isinstance(flow_id, str) or not re.fullmatch('[0-9a-f]{32}', flow_id):
        raise ValueError('该方案没有完成并保存的求解器报告。')
    prefix = 'case' + index + '_'
    files = {file['name']: file for file in task['files']}
    report_name = prefix + 'flow_report.json'
    if report_name in files:
        path = store.file(key, report_name)
        provenance = 'registered_report'
    else:
        path = (store.workflows.root / ('flow_' + flow_id) / 'report.json').resolve()
        if not path.is_relative_to(store.workflows.root.resolve()):
            raise ValueError('求解器报告路径无效。')
        provenance = 'linked_history'
    if not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        raise ValueError('找不到原求解器报告，或报告超出读取上限。')
    report = json.loads(path.read_text(encoding='utf-8'))
    if (report.get('kind') != 'flow' or report.get('physical_model') != air.MODEL
            or report.get('result_id') != flow_id or report.get('fluent_executed') is not True
            or any(report.get(field) != row.get(field) for field in ('domain_id', 'scheme_id', 'mesh_id'))
            or report.get('iterations_completed') != row.get('iterations')
            or report.get('numerical_criteria_met') is not row.get('numerical_criteria_met')):
        raise ValueError('求解器报告与该方案的来源不一致。')
    config = report['config']
    for field, value in task['config']['flow'].items():
        if config.get(field) != value:
            raise ValueError('求解器报告与本次运行的工况不一致。')
    for name in ('final.cas.h5', 'final.dat.h5', 'field_health.json'):
        item = files.get(prefix + name)
        if not item or item['sha256'] != report['artifact_sha256'].get(name):
            raise ValueError('求解器报告与任务保存文件的清单不一致。')
    # Check the small acceptance record without rereading potentially large HDF5 files.
    store.file(key, prefix + 'field_health.json')
    checked = _assessment(report)
    return dict(assessment=checked, iterations_completed=report['iterations_completed'],
                stop_reason=report.get('status'), provenance=provenance)
