import { afterEach, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { UIProvider } from "../components";
import { NasPage } from "../pages/Nas";
import { setCSRF } from "../api";

const clients: QueryClient[] = [];
afterEach(() => { clients.forEach(c => c.clear()); clients.length = 0; vi.unstubAllGlobals(); });
it("shows NAS entry and keeps remote SMB separate from the web switch", async () => {
  let state = { configured: true, domain: "nas.example.test", url: "https://nas.example.test", web_enabled: true, smb_enabled: true, web_online: true, smb_online: true, mount_bundle: true, checked_at: 1800000000, mount_url: "smb://127.0.0.1:1445/NAS" };
  const writes: Record<string, boolean>[] = [];
  vi.stubGlobal("fetch", vi.fn(async (_input: string, options: RequestInit = {}) => {
    if (options.method === "PUT") { const body = JSON.parse(String(options.body)); writes.push(body); state = { ...state, ...body }; return new Response(JSON.stringify({ ok: true })); }
    return new Response(JSON.stringify(state));
  }));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } }); clients.push(client); setCSRF("fixture-csrf");
  const { container } = render(<QueryClientProvider client={client}><UIProvider theme="light"><NasPage active /></UIProvider></QueryClientProvider>);
  expect(await screen.findByText("nas.example.test")).toBeTruthy();
  expect(container.querySelectorAll("h1,h2")).toHaveLength(0);
  expect((screen.getByRole("button", { name: /Mac 连接包/ }) as HTMLButtonElement).disabled).toBe(false);
  const opened = vi.spyOn(window, "open").mockReturnValue(null);
  const clicks = userEvent.setup();
  await clicks.click(screen.getByRole("button", { name: "实时同步" }));
  expect(opened).toHaveBeenLastCalledWith("https://nas.example.test/?sync=pair", "_blank", "noopener,noreferrer");
  await clicks.click(screen.getByRole("button", { name: "Mac 同步助手" }));
  expect(opened).toHaveBeenLastCalledWith("https://nas.example.test/static/desktop-v1/downloads/TreeRoot-Sync-Mac.zip?v=0.2.0", "_blank", "noopener,noreferrer");
  opened.mockRestore();
  const user = userEvent.setup(); await user.click(screen.getByRole("switch", { name: "远程 SMB 开关" }));
  expect(await screen.findByRole("dialog")).toBeTruthy();
  await user.keyboard("{Escape}"); expect(writes).toHaveLength(0);
  await user.click(screen.getByRole("switch", { name: "远程 SMB 开关" }));
  await user.click(await screen.findByRole("button", { name: "关闭访问" }));
  await waitFor(() => expect(writes).toEqual([{ smb_enabled: false }]));
  await waitFor(() => expect(screen.getByRole("switch", { name: "公网网页开关" }).getAttribute("aria-checked")).toBe("true"));
  await waitFor(() => expect((screen.getByRole("button", { name: /Mac 连接包/ }) as HTMLButtonElement).disabled).toBe(true));
});
