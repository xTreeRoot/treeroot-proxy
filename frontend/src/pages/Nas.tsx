import { Space, Switch } from "antd";
import { useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Download, RefreshCw, Copy } from "lucide-react";
import { date } from "../lib";
import { request, write } from "../api";
import { Badge, Button, Feedback, useRemote, useTask, useUI } from "../components";

type NasStatus = { configured: boolean; domain: string; url?: string; web_enabled: boolean; smb_enabled: boolean; web_online: boolean; smb_online: boolean; checked_at: number; latency_ms?: number; mount_url: string; mount_bundle: boolean };

export function NasPage({ active }: { active: boolean }) {
  const status = useRemote<NasStatus>(["nas"], "/nas", active, 10000);
  const cache = useQueryClient();
  const { pending, run } = useTask();
  const ui = useUI();
  const value = status.data;
  async function toggle(kind: "web_enabled" | "smb_enabled", enabled: boolean) {
    if (!enabled && !await ui.confirm(kind === "smb_enabled" ? "远程 SMB 连接" : "NAS 公网网页", "关闭访问", kind === "smb_enabled" ? "当前远程挂载连接会断开" : undefined)) return;
    await write("/nas", "PUT", { [kind]: enabled });
    await cache.invalidateQueries({ queryKey: ["nas"] });
    ui.notify(enabled ? "已开启" : "已关闭");
  }
  async function download() {
    const response = await request("/nas/mount-setup", { method: "POST", body: "{}" });
    if (!response.ok) throw new Error((await response.json()).detail || "下载失败");
    const url = URL.createObjectURL(await response.blob());
    const a = document.createElement("a"); a.href = url; a.download = "TreeRoot-NAS-Mac.zip"; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <div className="page-stack">
    <Feedback loading={status.isPending} error={status.error} retry={() => status.refetch()} />
    {value && <>
      <article className="panel nas-controls" aria-label="NAS 访问管控">
        <div className="nas-control-row"><span>公网网页</span><Badge tone={value.web_online ? "success" : "warning"}>{value.web_online ? "在线" : "离线"}</Badge><Switch aria-label="公网网页开关" checked={value.web_enabled} disabled={!value.configured || !!pending} loading={pending === "web"} onChange={enabled => run("web", () => toggle("web_enabled", enabled))} /></div>
        <div className="nas-control-row"><span>远程 SMB</span><Badge tone={value.smb_online ? "success" : "warning"}>{value.smb_online ? "通道在线" : "通道离线"}</Badge><Switch aria-label="远程 SMB 开关" checked={value.smb_enabled} disabled={!value.configured || !!pending} loading={pending === "smb"} onChange={enabled => run("smb", () => toggle("smb_enabled", enabled))} /></div>
        <dl className="server-details">
          <div className="server-detail"><dt>域名</dt><dd>{value.domain || "—"}</dd></div>
          <div className="server-detail"><dt>网页入口</dt><dd>{value.url ? <a href={value.url} target="_blank" rel="noreferrer">{value.url}</a> : "—"}</dd></div>
          <div className="server-detail"><dt>Mac 挂载地址</dt><dd><code>{value.mount_url}</code></dd></div>
          <div className="server-detail"><dt>延迟</dt><dd>{value.latency_ms == null ? "—" : `${value.latency_ms} ms`}</dd></div>
          <div className="server-detail"><dt>检查时间</dt><dd>{date(value.checked_at, true)}</dd></div>
        </dl>
        <Space wrap>
          <Button disabled={!!pending} onClick={() => status.refetch()}><RefreshCw size={15} />检测</Button>
          <Button disabled={!value.web_enabled || !value.url} onClick={() => value.url && window.open(value.url, "_blank", "noopener,noreferrer")}><ExternalLink size={15} />打开 NAS</Button>
          <Button disabled={!value.web_enabled || !value.url} onClick={() => value.url && window.open(`${value.url}/?sync=pair`, "_blank", "noopener,noreferrer")}><ExternalLink size={15} />实时同步</Button>
          <Button disabled={!value.web_enabled || !value.url} onClick={() => value.url && window.open(`${value.url}/static/desktop-v1/downloads/TreeRoot-Sync-Mac.zip?v=0.2.0`, "_blank", "noopener,noreferrer")}><Download size={15} />Mac 同步助手</Button>
          <Button variant="primary" busy={pending === "download"} disabled={!value.mount_bundle || !value.smb_enabled || !!pending} onClick={() => run("download", download)}><Download size={15} />Mac 连接包</Button>
          <Button onClick={() => run("copy", async () => { await navigator.clipboard.writeText(value.mount_url); ui.notify("已复制"); })}><Copy size={15} />复制挂载地址</Button>
        </Space>
      </article>
    </>}
  </div>;
}
