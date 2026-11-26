"use client";

import { useState } from "react";
import { Bell, Clock, LifeBuoy, Plus, Send, Trash2 } from "lucide-react";
import { api } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import { PageHeader } from "@/components/dashboard/shell";
import {
  Button,
  Card,
  CardBody,
  CardHeader,
  EmptyState,
  ErrorNote,
  Field,
  Input,
  Select,
  Spinner,
  Toggle,
} from "@/components/ui";
import { relativeTime } from "@/lib/utils";

type ChannelType = "discord" | "telegram" | "webhook";

const FIELDS: Record<ChannelType, { name: string; label: string; secret: boolean; placeholder: string }[]> = {
  discord: [{ name: "webhook_url", label: "Webhook URL", secret: true, placeholder: "https://discord.com/api/webhooks/…" }],
  telegram: [
    { name: "bot_token", label: "Bot token", secret: true, placeholder: "123456:ABC-DEF…" },
    { name: "chat_id", label: "Chat ID", secret: false, placeholder: "-1001234567890" },
  ],
  webhook: [{ name: "url", label: "Endpoint URL", secret: true, placeholder: "https://example.com/alerts" }],
};

export default function ChannelsPage() {
  const channels = useAsync(() => api.channels(), "channels");
  const shifts = useAsync(() => api.shifts(), "shifts");

  const [creating, setCreating] = useState(false);
  const [type, setType] = useState<ChannelType>("discord");
  const [name, setName] = useState("");
  const [fallback, setFallback] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [testResult, setTestResult] = useState<Record<number, string>>({});

  const [creatingShift, setCreatingShift] = useState(false);
  const [shiftName, setShiftName] = useState("");
  const [shiftStart, setShiftStart] = useState("08:00");
  const [shiftEnd, setShiftEnd] = useState("20:00");
  const [shiftTimezone, setShiftTimezone] = useState("UTC");
  const [shiftChannelIds, setShiftChannelIds] = useState<number[]>([]);
  const [shiftError, setShiftError] = useState<string | null>(null);
  const [shiftBusy, setShiftBusy] = useState(false);

  const create = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.createChannel({ name, type, config: values, is_fallback: fallback });
      setCreating(false);
      setName("");
      setFallback(false);
      setValues({});
      channels.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const createShift = async (event: React.FormEvent) => {
    event.preventDefault();
    setShiftBusy(true);
    setShiftError(null);
    try {
      await api.createShift({
        name: shiftName,
        start_time: shiftStart,
        end_time: shiftEnd,
        timezone: shiftTimezone || "UTC",
        channel_ids: shiftChannelIds,
      });
      setCreatingShift(false);
      setShiftName("");
      setShiftChannelIds([]);
      shifts.reload();
    } catch (err) {
      setShiftError(err instanceof Error ? err.message : String(err));
    } finally {
      setShiftBusy(false);
    }
  };

  const test = async (id: number) => {
    setTestResult((current) => ({ ...current, [id]: "Sending…" }));
    try {
      const result = await api.testChannel(id);
      setTestResult((current) => ({ ...current, [id]: result.detail }));
    } catch (err) {
      setTestResult((current) => ({
        ...current,
        [id]: err instanceof Error ? err.message : String(err),
      }));
    }
    channels.reload();
  };

  const channelName = (id: number) =>
    channels.data?.find((channel) => channel.id === id)?.name ?? `#${id}`;

  return (
    <>
      <PageHeader
        title="Alert channels"
        description="Where PulseWatch sends a notification when a monitor goes down and when it recovers. With on-call shifts, only the shift on duty is paged; fallback channels cover the gaps."
        actions={
          <Button variant="primary" size="sm" onClick={() => setCreating((value) => !value)}>
            <Plus className="h-3.5 w-3.5" aria-hidden />
            Add channel
          </Button>
        }
      />

      {channels.error ? <ErrorNote message={channels.error} /> : null}

      {creating ? (
        <Card className="mb-4">
          <CardHeader title="New channel" description="Credentials are encrypted before they are stored and never returned." />
          <CardBody>
            <form onSubmit={create} className="space-y-4">
              {error ? <ErrorNote message={error} /> : null}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Name" htmlFor="channel-name">
                  <Input
                    id="channel-name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="Ops channel"
                    required
                  />
                </Field>
                <Field label="Type" htmlFor="channel-type">
                  <Select
                    id="channel-type"
                    value={type}
                    onChange={(event) => {
                      setType(event.target.value as ChannelType);
                      setValues({});
                    }}
                  >
                    <option value="discord">Discord webhook</option>
                    <option value="telegram">Telegram bot</option>
                    <option value="webhook">Generic webhook</option>
                  </Select>
                </Field>
              </div>

              {FIELDS[type].map((field) => (
                <Field key={field.name} label={field.label} htmlFor={`channel-${field.name}`}>
                  <Input
                    id={`channel-${field.name}`}
                    type={field.secret ? "password" : "text"}
                    value={values[field.name] ?? ""}
                    onChange={(event) =>
                      setValues((current) => ({ ...current, [field.name]: event.target.value }))
                    }
                    placeholder={field.placeholder}
                    required
                  />
                </Field>
              ))}

              <Toggle
                checked={fallback}
                onChange={setFallback}
                label="Fallback channel"
                description="Paged when an incident opens at a moment no on-call shift covers."
              />

              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => setCreating(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" loading={busy} disabled={!name}>
                  Add channel
                </Button>
              </div>
            </form>
          </CardBody>
        </Card>
      ) : null}

      <Card className="mb-4">
        <CardHeader
          title="On-call shifts"
          description="An incident pages the shift whose window covers its start — the handover minute belongs to the incoming shift. The recovery goes to whoever received the alert, even after the rotation moves on."
          action={
            <Button size="sm" onClick={() => setCreatingShift((value) => !value)}>
              <Plus className="h-3.5 w-3.5" aria-hidden />
              Add shift
            </Button>
          }
        />
        {shifts.error ? <div className="px-5 py-3"><ErrorNote message={shifts.error} /></div> : null}

        {creatingShift ? (
          <CardBody className="border-b border-[var(--color-border)]">
            <form onSubmit={createShift} className="space-y-4">
              {shiftError ? <ErrorNote message={shiftError} /> : null}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Name" htmlFor="shift-name">
                  <Input
                    id="shift-name"
                    value={shiftName}
                    onChange={(event) => setShiftName(event.target.value)}
                    placeholder="Day shift"
                    required
                  />
                </Field>
                <Field label="Timezone" htmlFor="shift-timezone" hint="IANA name, e.g. Europe/Berlin">
                  <Input
                    id="shift-timezone"
                    value={shiftTimezone}
                    onChange={(event) => setShiftTimezone(event.target.value)}
                    placeholder="UTC"
                    required
                  />
                </Field>
                <Field label="On duty from" htmlFor="shift-start">
                  <Input
                    id="shift-start"
                    type="time"
                    value={shiftStart}
                    onChange={(event) => setShiftStart(event.target.value)}
                    required
                  />
                </Field>
                <Field
                  label="Until"
                  htmlFor="shift-end"
                  hint="A window past midnight (20:00–08:00) is fine; equal times cover the whole day."
                >
                  <Input
                    id="shift-end"
                    type="time"
                    value={shiftEnd}
                    onChange={(event) => setShiftEnd(event.target.value)}
                    required
                  />
                </Field>
              </div>

              <Field label="Channels paged while on duty">
                {channels.data && channels.data.length > 0 ? (
                  <div className="flex flex-wrap gap-2">
                    {channels.data.map((channel) => (
                      <label
                        key={channel.id}
                        className="flex items-center gap-1.5 rounded-lg border border-[var(--color-border-strong)] px-2.5 py-1.5 text-xs"
                      >
                        <input
                          type="checkbox"
                          className="accent-[var(--color-accent)]"
                          checked={shiftChannelIds.includes(channel.id)}
                          onChange={(event) =>
                            setShiftChannelIds((current) =>
                              event.target.checked
                                ? [...current, channel.id]
                                : current.filter((id) => id !== channel.id),
                            )
                          }
                        />
                        {channel.name}
                      </label>
                    ))}
                  </div>
                ) : (
                  <p className="text-[11px] text-[var(--color-ink-subtle)]">
                    Add a channel below first, then assign it here.
                  </p>
                )}
              </Field>

              <div className="flex justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => setCreatingShift(false)}>
                  Cancel
                </Button>
                <Button type="submit" variant="primary" loading={shiftBusy} disabled={!shiftName}>
                  Add shift
                </Button>
              </div>
            </form>
          </CardBody>
        ) : null}

        {shifts.loading && !shifts.data ? <Spinner /> : null}
        {shifts.data && shifts.data.length === 0 && !creatingShift ? (
          <EmptyState
            title="No on-call shifts"
            hint="Without shifts, every enabled channel is alerted. Add shifts to page only the team on duty — fallback channels cover any gap between windows."
          />
        ) : null}
        <div className="divide-y divide-[var(--color-border)]">
          {shifts.data?.map((shift) => (
            <div key={shift.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
              <Clock className="h-4 w-4 shrink-0 text-[var(--color-ink-subtle)]" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">
                  {shift.name}
                  <span className="ml-2 font-mono text-[11px] font-normal text-[var(--color-ink-subtle)]">
                    {shift.start_time}–{shift.end_time} · {shift.timezone}
                  </span>
                </p>
                <p className="truncate text-[11px] text-[var(--color-ink-subtle)]">
                  {shift.channel_ids.length > 0
                    ? shift.channel_ids.map((id) => channelName(id)).join(" · ")
                    : "No channels assigned"}
                </p>
              </div>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Delete ${shift.name}`}
                onClick={async () => {
                  if (!confirm(`Delete "${shift.name}"? Incidents already handed over keep their recipients.`)) return;
                  await api.deleteShift(shift.id).catch(() => undefined);
                  shifts.reload();
                }}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden />
              </Button>
            </div>
          ))}
        </div>
      </Card>

      <Card>
        <CardHeader title="Your channels" />
        {channels.loading && !channels.data ? <Spinner /> : null}
        {channels.data && channels.data.length === 0 ? (
          <EmptyState
            title="No alert channels"
            hint="Without one, incidents are still recorded — you just will not be told about them."
          />
        ) : null}
        <div className="divide-y divide-[var(--color-border)]">
          {channels.data?.map((channel) => (
            <div key={channel.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
              <Bell className="h-4 w-4 shrink-0 text-[var(--color-ink-subtle)]" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">
                  {channel.name}
                  <span className="ml-2 text-[11px] text-[var(--color-ink-subtle)]">{channel.type}</span>
                  {channel.is_fallback ? (
                    <span className="ml-2 rounded-md border border-[var(--color-border-strong)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--color-ink-muted)]">
                      fallback
                    </span>
                  ) : null}
                </p>
                <p className="truncate font-mono text-[11px] text-[var(--color-ink-subtle)]">
                  {Object.entries(channel.config)
                    .map(([key, value]) => `${key}: ${value}`)
                    .join("  ")}
                </p>
              </div>
              <div className="text-right text-[11px] text-[var(--color-ink-muted)]">
                <p>
                  {channel.delivered_count} delivered · {channel.failed_count} failed
                </p>
                <p className="text-[var(--color-ink-subtle)]">
                  {testResult[channel.id] ?? (channel.last_error ?? `used ${relativeTime(channel.last_used_at)}`)}
                </p>
              </div>
              <div className="flex gap-1">
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`${channel.is_fallback ? "Unset" : "Make"} fallback ${channel.name}`}
                  aria-pressed={channel.is_fallback}
                  title="Fallback: paged when no shift covers an incident"
                  onClick={async () => {
                    await api
                      .updateChannel(channel.id, { is_fallback: !channel.is_fallback })
                      .catch(() => undefined);
                    channels.reload();
                  }}
                >
                  <LifeBuoy
                    className={
                      channel.is_fallback
                        ? "h-3.5 w-3.5 text-[var(--color-accent)]"
                        : "h-3.5 w-3.5"
                    }
                    aria-hidden
                  />
                </Button>
                <Button size="sm" onClick={() => test(channel.id)}>
                  <Send className="h-3.5 w-3.5" aria-hidden />
                  Test
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Delete ${channel.name}`}
                  onClick={async () => {
                    if (!confirm(`Delete "${channel.name}"?`)) return;
                    await api.deleteChannel(channel.id).catch(() => undefined);
                    channels.reload();
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden />
                </Button>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </>
  );
}
