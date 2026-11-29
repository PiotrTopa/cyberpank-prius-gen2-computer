// Heater card for satellites with the `airmate` cap (prius-airmate-satellite):
// readings from SatelliteNode.telemetry, controls through the airmate_* REST
// commands. The board enforces its own range and safety limits whatever the
// UI sends; nothing here is stored in desired_config.
import { useState } from 'react';
import { ChevronDown, ChevronRight, Heater, Minus, Plus, RefreshCw, TriangleAlert } from 'lucide-react';
import type { SatelliteNode } from '../types';
import { cx, fmtAge } from '../lib/format';
import {
  SP_MAX, SP_MIN, SP_STEP, airmateTelemetry, clampSp, decodeButtons, decodeErrors,
  displayTextOk, heaterState, linkLossNote, manualParams, modeParams, staleReason,
} from '../lib/airmate';
import { Btn, Chip, DataRow, Dot, Meter, Panel, Segmented, StatusRow, type Tone } from './ui';

type Run = (key: string, name: string, params?: Record<string, unknown>) => Promise<boolean>;

const STATE_TONE: Record<string, Tone> = { auto: 'green', manual: 'amber', off: 'dim' };

const input = 'bg-ink-950 border border-ink-500 focus:border-hud-cyan/60 outline-none px-2 py-1 text-xs text-slate-100 tnum';

const Label = ({ children }: { children: React.ReactNode }) => (
  <span className="text-slate-500 text-xs uppercase tracking-wider">{children}</span>
);

export function AirmateCard({ n, now, busy, run, className }: {
  n: SatelliteNode;
  now: number;
  busy: string | null;
  run: Run;
  className?: string;
}) {
  const id = n.device_id;
  const t = airmateTelemetry(n);
  const state = heaterState(t);
  const stale = staleReason(n, t, now);
  const errors = decodeErrors(t.err);
  const buttons = decodeButtons(t.btn);
  const lossNote = linkLossNote(t);
  const ack = n.last_ack;
  const k = (s: string) => `airmate:${id}:${s}`;

  // Set-point draft: follows the reported value until the user steps it.
  const [spDraft, setSpDraft] = useState<number | null>(null);
  const sp = spDraft ?? t.sp ?? 20;
  const spDirty = spDraft != null && spDraft !== t.sp;
  const [advanced, setAdvanced] = useState(false);
  const [heat, setHeat] = useState(0);
  const [fan, setFan] = useState(true);
  const [text, setText] = useState('');
  const [bright, setBright] = useState(4);

  const sendSp = async () => {
    if (await run(k('sp'), 'airmate_set', { sat_id: id, setpoint: clampSp(sp) })) setSpDraft(null);
  };
  const sendMode = async (mode: 'auto' | 'off') => {
    const ok = await run(k('mode'), 'airmate_set', modeParams(id, mode, mode === 'auto' ? sp : undefined));
    if (ok && mode === 'auto') setSpDraft(null);
  };

  return (
    <Panel title={`Heater · ${n.name || `dev-${id}`}`} icon={Heater} tone={errors.length ? 'red' : 'amber'}
      className={className}
      stale={stale ? `${stale}${n.telemetry_ts ? ` · ${fmtAge(n.telemetry_ts, now)}` : ''}` : null}
      right={
        <span className="flex items-center gap-2">
          <Chip tone={state ? STATE_TONE[state] : 'dim'}>
            <Dot tone={state ? STATE_TONE[state] : 'dim'} pulse={state === 'auto'} />{state ?? '--'}
          </Chip>
          <Btn className="px-2 py-0.5 text-[0.6rem]" disabled={busy === k('status')} title="airmate_status"
            onClick={() => run(k('status'), 'airmate_status', { sat_id: id })}>
            <RefreshCw size={11} />
          </Btn>
        </span>
      }>
      {/* Readout */}
      <div className="flex items-end justify-between gap-3">
        <div className="flex items-baseline gap-1.5">
          <span className="text-4xl tnum text-slate-50">{t.t != null ? t.t.toFixed(1) : '--'}</span>
          <span className="text-slate-600 text-xs">°C</span>
        </div>
        <div className="flex flex-col items-end text-[0.7rem] uppercase tracking-wider">
          <span className="text-slate-500">set-point <span className="text-slate-100 tnum">{t.sp != null ? `${t.sp.toFixed(1)} °C` : '--'}</span></span>
          <span className="text-slate-600">link {n.online ? 'up' : 'down'} · status {n.telemetry_ts ? `${fmtAge(n.telemetry_ts, now)} ago` : 'never'}</span>
        </div>
      </div>

      {errors.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {errors.map((e) => <Chip key={e} tone="red"><TriangleAlert size={11} />{e}</Chip>)}
        </div>
      )}
      {t.err != null && t.err & 0x40 ? (
        <p className="text-[0.65rem] text-hud-amber">
          The board lost the ESP: the thermostat stays off until switched on again (Auto).
        </p>
      ) : null}
      {lossNote && state !== 'auto' && <p className="text-[0.65rem] text-hud-amber">{lossNote}</p>}

      {/* Primary control: Auto / Off + set-point */}
      <div className="flex flex-col gap-2">
        <Label>Mode</Label>
        <Segmented<'auto' | 'off'> value={state === 'auto' || state === 'off' ? state : null}
          options={[['auto', 'Auto'], ['off', 'Off']]} tone="green"
          disabled={busy === k('mode')} onChange={sendMode} />
        {state === 'manual' && (
          <span className="text-[0.65rem] text-hud-amber">manual mode on the board · Auto returns to the thermostat</span>
        )}
      </div>
      <div className="flex items-center justify-between gap-2">
        <Label>Set-point</Label>
        <div className="flex items-center gap-1.5">
          <Btn className="px-2 py-1" disabled={sp <= SP_MIN} onClick={() => setSpDraft(clampSp(sp - SP_STEP))}><Minus size={12} /></Btn>
          <span className={cx('w-16 text-center text-base tnum', spDirty ? 'text-hud-cyan' : 'text-slate-100')}>
            {sp.toFixed(1)}
          </span>
          <Btn className="px-2 py-1" disabled={sp >= SP_MAX} onClick={() => setSpDraft(clampSp(sp + SP_STEP))}><Plus size={12} /></Btn>
          <Btn tone="cyan" active={spDirty} disabled={!spDirty || busy === k('sp')} className="px-2 py-1"
            title={`airmate_set {setpoint} · ${SP_MIN}..${SP_MAX} °C`} onClick={sendSp}>Set</Btn>
        </div>
      </div>

      {/* State */}
      <div className="flex flex-col gap-2 border-t border-ink-700 pt-2">
        <Meter label="Heater" value={t.h} unit="%" pct={t.h} tone={t.h ? 'amber' : 'cyan'} />
        <StatusRow label="Thermostat" on={t.th} />
        <StatusRow label="PTC fan" on={t.fan} />
        <div className="flex items-center justify-between gap-2">
          <Label>USB output</Label>
          <div className="w-32">
            <Segmented<'on' | 'off'> value={t.usb == null ? null : t.usb ? 'on' : 'off'}
              options={[['on', 'On'], ['off', 'Off']]} disabled={busy === k('usb')}
              onChange={(v) => run(k('usb'), 'airmate_set', { sat_id: id, usb: v === 'on' })} />
          </div>
        </div>
        <DataRow label="Input" value={t.vin != null ? t.vin.toFixed(1) : null} unit="V"
          tone={t.vin != null && (t.vin < 20 || t.vin > 28) ? 'amber' : undefined} />
        <DataRow label="Board" value={t.board === false ? 'missing' : t.board ? `mode ${t.mode ?? '?'}` : null}
          tone={t.board === false ? 'red' : undefined} />
        {buttons.length > 0 && <DataRow label="Buttons" value={buttons.join(' · ')} />}
        <DataRow label="Link loss" value={t.lls ? `${t.lls}${t.llp != null ? ` · policy ${t.llp}` : ''}` : null}
          tone={t.lls && t.lls !== 'ok' ? 'amber' : undefined} />
        {ack?.cmd && (
          <div className="flex justify-between items-baseline gap-3 text-[0.7rem]">
            <span className="text-slate-500 uppercase tracking-wider">Last ack</span>
            <span className={ack.ok === false ? 'text-hud-red' : 'text-hud-green'}>
              {ack.cmd} {ack.ok === false ? `failed: ${ack.err ?? '?'}` : 'ok'}
              <span className="text-slate-600"> · {fmtAge(ack.ts, now)}</span>
            </span>
          </div>
        )}
        <span className="text-[0.6rem] text-slate-600 normal-case">
          {[t.bfw, t.ver, t.rst ? `reset ${t.rst}` : null].filter(Boolean).join(' · ')}
        </span>
      </div>

      {/* Advanced / manual */}
      <button className="flex items-center gap-1.5 text-[0.7rem] uppercase tracking-wider text-slate-500 hover:text-slate-200 self-start"
        onClick={() => setAdvanced(!advanced)}>
        {advanced ? <ChevronDown size={12} /> : <ChevronRight size={12} />} Advanced
      </button>
      {advanced && (
        <div className="flex flex-col gap-3 border border-hud-amber/30 p-3">
          <p className="text-[0.65rem] text-hud-amber flex gap-1.5">
            <TriangleAlert size={12} className="shrink-0 mt-0.5" />
            Manual mode drives the heater directly and bypasses the thermostat. The board still
            applies its own limits (over-temperature and NTC latches, heater and ESP watchdogs), and the
            satellite ends manual mode when the car link drops. Custom display text also puts the board
            in manual mode (text "auto" hands the display back). Use Auto to hand back.
          </p>
          <label className="flex flex-col gap-1">
            <span className="flex justify-between"><Label>Heater duty</Label><span className="text-xs tnum text-slate-100">{heat} %</span></span>
            <input type="range" min={0} max={100} step={5} value={heat} onChange={(e) => setHeat(Number(e.target.value))} />
          </label>
          <div className="flex items-center justify-between gap-2">
            <Label>Fan</Label>
            <div className="w-32">
              <Segmented<'on' | 'off'> value={fan ? 'on' : 'off'} options={[['on', 'On'], ['off', 'Off']]}
                onChange={(v) => setFan(v === 'on')} />
            </div>
          </div>
          <div className="flex gap-2">
            <Btn tone="amber" className="flex-1" disabled={busy === k('manual')}
              onClick={() => run(k('manual'), 'airmate_set', manualParams(id, heat, fan))}>Apply manual</Btn>
            <Btn className="flex-1" disabled={busy === k('local')} title="airmate_local: board thermostat in charge, on/off unchanged"
              onClick={() => run(k('local'), 'airmate_local', { sat_id: id })}>Leave manual</Btn>
          </div>
          <div className="flex flex-wrap items-end gap-2 border-t border-ink-700 pt-2">
            <label className="flex flex-col gap-1">
              <Label>Display text</Label>
              <input className={cx(input, 'w-20', !displayTextOk(text) && 'border-hud-red/60')} value={text}
                maxLength={8} placeholder="≤4" onChange={(e) => setText(e.target.value)} />
            </label>
            <label className="flex flex-col gap-1">
              <Label>Bright</Label>
              <select className={cx(input, 'w-16')} value={bright} onChange={(e) => setBright(Number(e.target.value))}>
                {[1, 2, 3, 4, 5, 6, 7, 8].map((b) => <option key={b} value={b}>{b}</option>)}
              </select>
            </label>
            <Btn className="py-1" disabled={!displayTextOk(text) || busy === k('disp')}
              onClick={() => run(k('disp'), 'airmate_display', { sat_id: id, text, bright })}>Send</Btn>
            <Btn className="py-1" disabled={busy === k('disp')}
              onClick={() => run(k('disp'), 'airmate_display', { sat_id: id, bright })}>Bright only</Btn>
          </div>
        </div>
      )}
    </Panel>
  );
}
