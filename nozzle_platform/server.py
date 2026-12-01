"""Loopback-only HTTP host for a local engineering application; no cloud calls."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import socket
import traceback
import shutil
from urllib.parse import unquote, urlsplit

from nozzle_platform.design import DesignStore, MAX_ARRAY_NOZZLES, MAX_ARRAY_PREVIEW_TRIANGLES
from nozzle_platform.domains import DomainStore
from nozzle_platform.models import MAX_UPLOAD_BYTES, ModelStore
from nozzle_platform.workflows import WorkflowStore
from nozzle_platform.review_reports import ReviewStore
from nozzle_platform.pipelines import PipelineStore
from nozzle_platform.presets import PresetStore
from nozzle_platform.geometry_library import GeometryLibrary
from nozzle_platform.projects import ProjectStore
from nozzle_platform.external_meshes import ExternalMeshStore


STATIC = Path(__file__).with_name("static")


class PlatformServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, root, *, archive=None, gmsh_path=None, fluent=None):
        if address[0] != "127.0.0.1":
            raise ValueError("The local application only binds to 127.0.0.1.")
        self.models = ModelStore(Path(root) / "models", archive=archive, gmsh_path=gmsh_path)
        self.designs = DesignStore(Path(root) / "designs", self.models)
        self.geometry_library=GeometryLibrary(Path(root)/'geometry_library',self.designs)
        self.projects=ProjectStore(Path(root)/'projects',self.geometry_library)
        self.external_meshes=ExternalMeshStore(Path(root)/'external_meshes')
        self.domains = DomainStore(Path(root) / "domains", self.models, self.designs)
        self.workflows = WorkflowStore(Path(root) / "workflows", self.domains, fluent=fluent)
        self.reviews = ReviewStore(Path(root) / 'verification_reports')
        self.pipelines = PipelineStore(Path(root) / 'pipelines',self.designs,self.domains,self.workflows)
        examples=Path(__file__).parents[1]/'examples'
        self.presets = PresetStore(Path(root)/'presets',self.models,builtin=[examples/n for n in ['b0_air_coldflow_preset.json','b0_air_pair_preset.json','b0_coldflow_preset.json']])
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    server_version = "NozzlePlatform/0.5"

    def log_message(self, fmt, *args):
        print(fmt % args, flush=True)

    def send_data(self, raw, content_type, status=200, *, attachment=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.end_headers()
        self.wfile.write(raw)

    def json(self, value, status=200):
        self.send_data(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"),
                       "application/json; charset=utf-8", status)

    def send_file(self,path,content_type,*,attachment=None):
        self.send_response(200);self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(path.stat().st_size));self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data: blob:; frame-ancestors 'none'; base-uri 'none'")
        if attachment:self.send_header('Content-Disposition','attachment; filename="'+attachment+'"')
        self.end_headers()
        with path.open('rb') as stream:shutil.copyfileobj(stream,self.wfile,length=1024**2)

    def trusted_host(self):
        host = self.headers.get("Host", "")
        return host in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

    def do_GET(self):
        if not self.trusted_host():
            return self.json({"error": "仅接受本机访问。"}, 403)
        path = urlsplit(self.path).path
        if path=='/api/geometry-library':return self.json(self.server.geometry_library.catalog())
        if path=='/api/projects':return self.json(self.server.projects.catalog())
        if path=='/api/external-meshes':return self.json({'entries':self.server.external_meshes.catalog()})
        if path.startswith('/api/external-meshes/'):
            try:return self.json(self.server.external_meshes.get(path.removeprefix('/api/external-meshes/')))
            except (ValueError,OSError,KeyError,TypeError) as error:return self.json({'error':str(error)},404)
        if path.startswith('/geometry-library-files/'):
            try:
                parts=path.removeprefix('/geometry-library-files/').split('/')
                if len(parts)!=2:raise ValueError('几何库路径无效。')
                file=self.server.geometry_library.file(*parts)
                return self.send_file(file,'image/svg+xml' if file.suffix=='.svg' else 'application/json; charset=utf-8',attachment=None if file.suffix=='.svg' else parts[1])
            except (ValueError,OSError,KeyError,TypeError) as error:return self.json({'error':str(error)},404)
        if path=='/api/presets':return self.json({'presets':self.server.presets.catalog()})
        if path.startswith('/preset-files/'):
            try:
                name=path.removeprefix('/preset-files/')
                if not name.endswith('.json'):raise ValueError('预设文件路径无效。')
                file=self.server.presets.export(name[:-5])
                return self.send_file(file,'application/json; charset=utf-8',attachment='nozzle_preset_'+name)
            except (OSError,ValueError,KeyError,TypeError) as error:return self.json({'error':str(error)},404)
        if path=='/api/pipelines':return self.json({'tasks':self.server.pipelines.catalog()})
        if path.startswith('/api/pipeline-air-checks/'):
            try:
                from nozzle_platform.pipeline_air_checks import load
                key, index = path.removeprefix('/api/pipeline-air-checks/').split('/')
                return self.json(load(self.server.pipelines, key, index))
            except (ValueError, OSError, KeyError, TypeError, AttributeError, OverflowError, RecursionError) as error:
                return self.json({'error':str(error)},404)
        if path.startswith('/api/pipelines/'):
            try:return self.json(self.server.pipelines.status(path.removeprefix('/api/pipelines/')))
            except ValueError as error:return self.json({'error':str(error)},404)
        if path.startswith('/pipeline-files/'):
            try:
                parts=path.removeprefix('/pipeline-files/').split('/')
                if len(parts)!=2:raise ValueError('文件路径无效。')
                file=self.server.pipelines.file(*parts)
                content_type={'.png':'image/png','.svg':'image/svg+xml','.csv':'text/csv; charset=utf-8','.json':'application/json; charset=utf-8','.zip':'application/zip'}.get(file.suffix,'application/octet-stream')
                return self.send_file(file,content_type,attachment=None if file.suffix in {'.png','.svg'} else parts[1])
            except (OSError,ValueError,KeyError) as error:return self.json({'error':str(error)},404)
        if path=='/api/verification-reports':
            return self.json({'reports':self.server.reviews.catalog()})
        if path.startswith('/api/verification-reports/'):
            try:return self.json(self.server.reviews.get(path.removeprefix('/api/verification-reports/')))
            except (ValueError,OSError,KeyError,TypeError) as error:return self.json({'error':str(error)},404)
        if path.startswith('/verification-files/'):
            try:
                parts=path.removeprefix('/verification-files/').split('/')
                if len(parts)!=2:raise ValueError('报告文件路径无效。')
                file=self.server.reviews.file(*parts)
                types={'.png':'image/png','.csv':'text/csv; charset=utf-8','.json':'application/json; charset=utf-8','.txt':'text/plain; charset=utf-8','.zip':'application/zip'}
                return self.send_data(file.read_bytes(),types[file.suffix],attachment=None if file.suffix=='.png' else file.name)
            except (ValueError,OSError,KeyError,TypeError) as error:return self.json({'error':str(error)},404)
        if path == "/api/bootstrap":
            return self.json({"milestone": 5, "version": "0.5.0", "models": self.server.models.catalog(),
                              "simulation_available": self.server.workflows.capability()['fluent_available'],
                              "workflow":self.server.workflows.capability(), "power_basis": "fuel_input",
                              "geometry_limits": {"count": MAX_ARRAY_NOZZLES, "preview_triangles": MAX_ARRAY_PREVIEW_TRIANGLES}})
        if path.startswith('/api/jobs/'):
            try:
                return self.json(self.server.workflows.status(path.removeprefix('/api/jobs/')))
            except ValueError as error:
                return self.json({'error':str(error)},404)
        if path.startswith("/downloads/"):
            key = path.removeprefix("/downloads/")
            with self.server.designs.lock:
                file = self.server.designs.downloads.get(key)
            if not file or not file.is_file():
                return self.json({"error": "下载已失效，请重新导出。"}, 404)
            filename = file.name if file.name.isascii() else 'nozzle_result.zip'
            return self.send_data(file.read_bytes(), "application/zip", attachment=filename)
        files = {"/": "index.html", "/app.js": "app.js", "/app.css": "app.css", "/viewer.js": "viewer.js",
                 "/domain.js":"domain.js","/domain.css":"domain.css",'/simulation.js':'simulation.js','/simulation.css':'simulation.css',
                 '/study.js':'study.js','/pipeline.js':'pipeline.js','/pipeline.css':'pipeline.css','/validation.html':'validation.html','/validation.js':'validation.js','/validation.css':'validation.css'}
        files.update({'/presets.js':'presets.js','/presets.css':'presets.css'})
        files.update({'/projects.js':'projects.js'})
        files.update({'/external_meshes.js':'external_meshes.js','/external_meshes.css':'external_meshes.css'})
        files.update({'/design_assist.js':'design_assist.js','/design_assist.css':'design_assist.css'})
        files.update({'/geometry_workspace.js':'geometry_workspace.js','/geometry_workspace.css':'geometry_workspace.css'})
        files.update({'/beginner.js':'beginner.js','/beginner.css':'beginner.css'})
        if path not in files:
            return self.json({"error": "页面不存在。"}, 404)
        file = STATIC / files[path]
        content_type = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}[file.suffix]
        self.send_data(file.read_bytes(), content_type + "; charset=utf-8")

    def do_POST(self):
        if not self.trusted_host() or self.headers.get("Origin") != "http://" + self.headers.get("Host", ""):
            return self.json({"error": "请从本机平台页面发起操作。"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_UPLOAD_BYTES:
                return self.json({"error": "请求为空或超过 20 MB。"}, 413)
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("上传未完成，请重试。")
            path = urlsplit(self.path).path
            if path == "/api/import":
                name = unquote(self.headers.get("X-Filename", "model.step")).replace("\\", "/").rsplit("/", 1)[-1]
                return self.json(self.server.models.add_source(name, raw))
            if path in ('/api/geometry-library-import', '/api/project-import'):
                if self.headers.get_content_type()!='application/zip':
                    raise ValueError('请上传平台导出的 ZIP 文件。')
                with self.server.workflows.lock:
                    if self.server.workflows.active or self.server.workflows.reservation:
                        raise ValueError('本机计算运行时不导入其他模型，请先结束当前任务。')
                store = self.server.projects if path == '/api/project-import' else self.server.geometry_library
                return self.json(store.import_package(raw))
            if self.headers.get_content_type() != "application/json":
                raise ValueError("请求必须使用 JSON。")
            def reject(value):
                raise ValueError("数值必须有限。")
            data = json.loads(raw, parse_constant=reject)
            if not isinstance(data, dict):
                raise ValueError("参数必须是对象。")
            if path == "/api/load-model":
                return self.json(self.server.models.load(data.get("source_id"), axis=data.get("axis", "y"), origin=data.get("origin")))
            if path == "/api/starter-model":
                if data:
                    raise ValueError("示例模型无需填写参数。")
                model = self.server.models.load_starter()
                return self.json({"model": model, "models": self.server.models.catalog()})
            if path == "/api/generate":
                return self.json(self.server.designs.create(data))
            if path == "/api/design-assist":
                return self.json(self.server.designs.advise(data))
            if path == "/api/design-assist-adopt":
                return self.json(self.server.designs.adopt(data))
            if path=='/api/design-compare':return self.json(self.server.designs.compare(data))
            if path=='/api/design-compare-export':return self.json(self.server.designs.export_comparison(data))
            if path=='/api/geometry-library-save':return self.json(self.server.geometry_library.save(data))
            if path in ('/api/geometry-library-compare','/api/geometry-library-compare-export'):
                from nozzle_platform.saved_comparison import compare,export
                action=export if path.endswith('-export') else compare
                return self.json(action(self.server.geometry_library,data))
            if path in ('/api/geometry-library-load','/api/geometry-library-export'):
                if set(data)!={'entry_id'}:raise ValueError('几何方案库操作仅接受 entry_id。')
                if path.endswith('-load'):
                    with self.server.workflows.lock:
                        if self.server.workflows.active or self.server.workflows.reservation:raise ValueError('本机计算运行时不载入其他模型，请先结束当前任务。')
                    return self.json(self.server.geometry_library.load(data['entry_id']))
                return self.json(self.server.geometry_library.export(data['entry_id']))
            if path=='/api/pipeline':return self.json(self.server.pipelines.start(data),202)
            if path=='/api/pipeline-reviewed':
                result=self.server.pipelines.start_reviewed(data)
                return self.json(result,202 if result['started'] else 200)
            if path=='/api/pipeline-from-mesh':
                if 'job_id' not in data or set(data)-{'job_id','iterations'}:raise ValueError('网格复用仅接受原任务编号及可选的减少步数上限，物理参数沿用快照。')
                return self.json(self.server.pipelines.start_from_mesh(data['job_id'],iterations=data.get('iterations')),202)
            if path=='/api/pipeline-export':return self.json(self.server.pipelines.export(data.get('job_id')))
            if path=='/api/pipeline-source':return self.json(self.server.pipelines.restore_source(data.get('job_id')))
            if path=='/api/pipeline-restore':
                if set(data)!={'job_id'}:raise ValueError('请提供一个运行编号。')
                return self.json(self.server.pipelines.restore_configuration(data['job_id']))
            if path=='/api/pipeline-check':return self.json(self.server.pipelines.preflight(data))
            if path=='/api/project-export':
                if set(data)!={'project_id'}:raise ValueError('请提供工程编号。')
                return self.json(self.server.projects.export(data['project_id']))
            if path in ('/api/external-mesh-import','/api/external-mesh-mapping'):
                with self.server.workflows.lock:
                    if self.server.workflows.active or self.server.workflows.reservation:
                        raise ValueError('本机任务运行时已锁定，请结束后再导入外部网格或更新边界对应。')
                if path=='/api/external-mesh-import':
                    if set(data)-{'path','name','notes'} or 'path' not in data:
                        raise ValueError('外部网格导入仅接受 path 及可选的 name、notes。')
                    return self.json(self.server.external_meshes.import_file(data['path'],name=data.get('name'),notes=data.get('notes')))
                if set(data)-{'mesh_id','mappings','notes'} or 'mesh_id' not in data or 'mappings' not in data:
                    raise ValueError('边界对应保存仅接受 mesh_id、mappings 及可选的 notes。')
                return self.json(self.server.external_meshes.save_mapping(data['mesh_id'],data['mappings'],notes=data.get('notes')))
            if path in ('/api/project-save','/api/project-load'):
                with self.server.workflows.lock:
                    if self.server.workflows.active or self.server.workflows.reservation:
                        raise ValueError('本机任务运行时配置已锁定，请结束后再保存或恢复工程。')
                if path=='/api/project-save':return self.json(self.server.projects.save(data))
                if set(data)!={'project_id'}:raise ValueError('请提供工程编号。')
                return self.json(self.server.projects.load(data['project_id']))
            if path in ('/api/preset-save','/api/preset-load','/api/preset-import','/api/preset-apply-to-scheme'):
                with self.server.workflows.lock:
                    if self.server.workflows.active or self.server.workflows.reservation:raise ValueError('本机任务运行时参数已锁定，请结束后再载入或保存其他预设。')
                if path=='/api/preset-import':return self.json(self.server.presets.import_settings(data))
                if path=='/api/preset-apply-to-scheme':return self.json(self.server.presets.apply_to_scheme(data,self.server.designs))
                if path=='/api/preset-save':
                    if set(data)!={'name','request'}:raise ValueError('请提供预设名称和完整参数。')
                    return self.json(self.server.presets.store(data['name'],data['request']))
                if set(data)!={'preset_id'}:raise ValueError('请提供预设编号。')
                return self.json(self.server.presets.load(data['preset_id']))
            if path == "/api/domain":
                return self.json(self.server.domains.create(data))
            if path == '/api/mesh':
                return self.json(self.server.workflows.start_mesh(data),202)
            if path == '/api/coldflow':
                return self.json(self.server.workflows.start_flow(data),202)
            if path == '/api/mesh-study':
                return self.json(self.server.workflows.start_study(data),202)
            if path == '/api/stop-job':
                return self.json(self.server.workflows.stop(data.get('job_id')))
            if path == '/api/export-result':
                return self.json(self.server.workflows.export(data.get('result_id'),data.get('domain_id'),data.get('scheme_id')))
            if path == "/api/export-domain":
                return self.json(self.server.domains.export(data.get("domain_id"),data.get("scheme_id")))
            if path == "/api/export":
                if type(data.get("cad", False)) is not bool:
                    raise ValueError("CAD 导出选项必须为布尔值。")
                return self.json(self.server.designs.export(data.get("scheme_id"), cad=data.get("cad", False)))
            return self.json({"error": "接口不存在。"}, 404)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            self.json({"error": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self.json({"error": "本次操作未完成，已保留本地记录。请检查运行窗口。"}, 500)
