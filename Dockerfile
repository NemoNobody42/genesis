FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /state /data && chown 10001 /state /data
COPY access_settings.py native_tools.py guided.py handbook.py handbook.md internet.py server.py worker.py agency.py protocols.py agent_templates.py team.py sync_config.py engines.py usage.py context.py comms.py panels.py connections.py sorting.py engine_tools.py engine_config.py engine_docs.py control.py ./
COPY backups.py slack.py past.py recollection.py push.py questions.py reactions.py vitals.py mcp_login.py folders.py wakeups.py replies.py claims.py browser.py hangup.py attachments.py formats.py integrations.py routing.py updater.py update_host.py reports.py channels.py firewall.py oversight.py cloud.py voice.py goals.py pictures.py documents.py machines.py speak.py connector.py host_usage.py openclaw_setup.py hermes_setup.py antigravity_setup.py antigravity_box.py ./
COPY static static
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONTZPATH=""
CMD ["python","-m","uvicorn","server:app","--host","0.0.0.0","--port","8000","--no-proxy-headers","--no-access-log","--ws","websockets","--ws-max-size","33554432"]
