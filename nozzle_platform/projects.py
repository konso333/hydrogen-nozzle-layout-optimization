"""Immutable local working configurations bound to checked original geometry."""
import copy
import hashlib
import io
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid
import zipfile

from nozzle_platform.geometry_import import MAX_METADATA_BYTES, PACKAGE_FILES, document, read_checked_zip
from nozzle_platform.geometry_library import read_json
from nozzle_platform.geometry_records import canonical, digest, verify_scheme
from nozzle_platform.presets import settings
from nozzle_platform.models import MAX_UPLOAD_BYTES

PROJECT_LIMITS = {'record.json': 4096, 'project.json': 128 * 1024}
PROJECT_FILES = PACKAGE_FILES | set(PROJECT_LIMITS)
PACKAGE_LIMITS = dict.fromkeys(PROJECT_FILES, MAX_METADATA_BYTES) | PROJECT_LIMITS
PACKAGE_LIMITS['single_nozzle.step'] = MAX_UPLOAD_BYTES


def checked_request(name, request, scheme):
    if not isinstance(request, dict) or request.get('design') != scheme['request']:
        raise ValueError('当前参数与排布不一致，请重新生成或载入排布后保存工程。')
    request = copy.deepcopy(request)
    selected = request.pop('selected_scheme_id', scheme['scheme_id'])
    if selected != scheme['scheme_id']:
        raise ValueError('工程引用的排布不一致，请重新载入方案。')
    ref = scheme['model']
    reference = dict(source_sha256=ref['source_id'], source_unit=ref['source_unit'], name=ref['name'],
                     axis=ref['axis'], origin_input_mm=ref['origin_input_mm'], model_engine=ref['model_engine'])
    return settings(dict(schema_version=1, name=name, model_reference=reference, request=request))['request']


class ProjectStore:
    def __init__(self, root, geometry):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.geometry = geometry
        self.lock = threading.RLock()

    def folder(self, key):
        if not isinstance(key, str) or not re.fullmatch('[0-9a-f]{64}', key):
            raise ValueError('工程编号无效。')
        folder = self.root / ('project_' + key)
        if not folder.resolve().is_relative_to(self.root):
            raise ValueError('工程路径超出本机工程库。')
        return folder

    def read(self, key):
        folder = self.folder(key)
        for name, limit in PROJECT_LIMITS.items():
            path = folder / name
            if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file() or path.stat().st_size > limit:
                raise ValueError('工程文件缺失或超出大小限制，原记录已保留。')
        meta = read_json(folder / 'record.json')
        doc = read_json(folder / 'project.json')
        raw = (folder / 'project.json').read_bytes()
        self.validate_document(key, meta, doc, raw)
        _, scheme = self.geometry.read(doc['geometry_entry_id'])
        self.validate_binding(doc, scheme)
        return meta, doc, scheme

    @staticmethod
    def validate_document(key, meta, doc, raw):
        if (not isinstance(meta, dict) or set(meta) != {'schema_version', 'project_id', 'created_epoch', 'document_sha256', 'solver_started'}
                or type(meta['schema_version']) is not int or meta['schema_version'] != 1 or meta['project_id'] != key
                or meta['solver_started'] is not False or type(meta['created_epoch']) not in (int, float)
                or not math.isfinite(meta['created_epoch'])):
            raise ValueError('工程清单无效。')
        if (not isinstance(doc, dict) or set(doc) != {'schema_version', 'name', 'geometry_entry_id', 'request'}
                or type(doc['schema_version']) is not int or doc['schema_version'] != 1):
            raise ValueError('工程格式不支持。')
        if hashlib.sha256(raw).hexdigest() != meta['document_sha256'] or digest(doc) != key:
            raise ValueError('工程文件哈希改变，已停止恢复。')

    @staticmethod
    def validate_binding(doc, scheme):
        if (not isinstance(doc['request'], dict) or 'selected_scheme_id' in doc['request']
                or checked_request(doc['name'], doc['request'], scheme) != doc['request']):
            raise ValueError('工程参数与原排布或确认状态不一致。')

    def summary(self, meta, doc, scheme):
        return dict(project_id=meta['project_id'], name=doc['name'], created_epoch=meta['created_epoch'], available=True,
                    N=scheme['request']['N'], family=scheme['request']['family'], geometry_entry_id=doc['geometry_entry_id'],
                    physical_model=doc['request']['flow'].get('physical_model', 'h2-air'), scientific_eligible=False)

    def catalog(self):
        def modified(path):
            try: return path.stat().st_mtime
            except OSError: return 0.
        folders = sorted(self.root.glob('project_*'), key=modified, reverse=True)
        rows = []
        for folder in folders[:100]:
            key = folder.name.removeprefix('project_')
            try:
                rows.append(self.summary(*self.read(key)))
            except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
                rows.append(dict(project_id=key, name='工程不可用', available=False, error=str(error)))
        return dict(projects=rows, total_records=len(folders), display_limit=100)

    def save(self, payload):
        if not isinstance(payload, dict) or set(payload) != {'name', 'scheme_id', 'request'}:
            raise ValueError('请提供工程名称、当前排布和完整工况。')
        scheme = copy.deepcopy(self.geometry.designs.get(payload['scheme_id']))
        verify_scheme(scheme)
        self.geometry.reference(scheme)
        request = checked_request(payload['name'], payload['request'], scheme)
        name = payload['name'].strip()
        geometry = self.geometry.save(dict(name=name, scheme_id=scheme['scheme_id']))
        doc = dict(schema_version=1, name=name, geometry_entry_id=geometry['entry']['entry_id'], request=request)
        key = digest(doc)
        raw = canonical(doc).encode('utf-8')
        meta = dict(schema_version=1, project_id=key, created_epoch=time.time(),
                    document_sha256=hashlib.sha256(raw).hexdigest(), solver_started=False)
        return self.publish(meta, doc, scheme)

    def publish(self, meta, doc, scheme):
        key = meta['project_id']
        folder = self.folder(key)
        raw = canonical(doc).encode('utf-8')
        with self.lock:
            if folder.exists():
                return dict(project=self.summary(*self.read(key)), already_saved=True)
            with tempfile.TemporaryDirectory(prefix='.saving_', dir=self.root) as temporary:
                staged = Path(temporary) / 'record'
                staged.mkdir()
                (staged / 'project.json').write_bytes(raw)
                (staged / 'record.json').write_text(canonical(meta), encoding='utf-8')
                try:
                    os.rename(staged, folder)
                except OSError:
                    if not folder.is_dir(): raise
                    return dict(project=self.summary(*self.read(key)), already_saved=True)
        return dict(project=self.summary(meta, doc, scheme), already_saved=False)

    def export(self, key):
        meta, doc, _ = self.read(key)
        files = self.geometry.package_files(doc['geometry_entry_id'])
        files['record.json'] = canonical(meta).encode('utf-8')
        files['project.json'] = canonical(doc).encode('utf-8')
        self.validate_document(key, meta, doc, files['project.json'])
        files['README.txt'] = (
            '喷嘴平台工程包\n包含单喷嘴 STEP、原排布、坐标、参考点和工况。\n'
            '在仿真工作台导入，再从工程列表载入。供气模板需要重新确认。\n'
            '不含流体域、网格、Fluent 文件或求解结果。\n'
        ).encode('utf-8')
        if any(len(raw) > PACKAGE_LIMITS[name] for name, raw in files.items()):
            raise ValueError('工程包含超出导入大小限制的文件。')
        manifest = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, raw in files.items():
                archive.writestr(name, raw)
            archive.writestr('manifest.json', canonical(manifest))
        if stream.tell() > MAX_UPLOAD_BYTES:
            raise ValueError('工程包超过 20 MB，无法在平台中导入。')
        directory = self.root / 'downloads'
        directory.mkdir(exist_ok=True)
        token = uuid.uuid4().hex
        path = directory / (token + '.zip')
        path.write_bytes(stream.getbuffer())
        with self.geometry.designs.lock:
            self.geometry.designs.downloads[token] = path
        return dict(download_url='/downloads/' + token, filename='nozzle_project_' + key[:10] + '.zip')

    def import_package(self, raw):
        files = read_checked_zip(raw, PROJECT_FILES, label='工程包', limits=PACKAGE_LIMITS)
        meta, doc = document(files['record.json']), document(files['project.json'])
        entry, scheme = document(files['entry.json']), document(files['scheme.json'])
        key = meta.get('project_id')
        self.folder(key)
        self.validate_document(key, meta, doc, files['project.json'])
        if files['project.json'] != canonical(doc).encode('utf-8'):
            raise ValueError('工程配置文件不是平台导出的原始格式。')
        if doc['geometry_entry_id'] != entry.get('entry_id'):
            raise ValueError('工程引用的几何记录与包内排布不同。')
        verify_scheme(scheme)
        self.validate_binding(doc, scheme)
        self.geometry.import_files(files, entry, scheme)
        return self.publish(meta, doc, scheme)

    def load(self, key):
        meta, doc, scheme = self.read(key)
        data = self.geometry.load(doc['geometry_entry_id'])
        data['request'] = dict(copy.deepcopy(doc['request']), selected_scheme_id=scheme['scheme_id'])
        data['project'] = self.summary(meta, doc, scheme)
        return data
