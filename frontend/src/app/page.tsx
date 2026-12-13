'use client';
import {useState} from 'react';
import type {Health, SessionCreated} from '../lib/contracts';
const base=process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000';
export default function Home(){
 const [status,setStatus]=useState('Not checked'); const [session,setSession]=useState<SessionCreated|null>(null);
 async function check(){try {const r=await fetch(`${base}/health`);if(!r.ok)throw new Error(`HTTP ${r.status}`);const h:Health=await r.json();setStatus(`Backend ${h.status} · contract ${h.contract_version}`);}catch{setStatus('Backend unavailable');}}
 async function create(){try{const r=await fetch(`${base}/api/v1/sessions`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({domain:'fintech'})});if(!r.ok)throw new Error(`HTTP ${r.status}`);setSession(await r.json());setStatus('Session created on backend');}catch{setStatus('Session creation failed');}}
 return <main className="mx-auto max-w-4xl p-12"><p className="text-sm tracking-widest text-cyan-400">PROOFGATE / PHASE 0</p><h1 className="my-5 text-4xl font-semibold">Mission Control baseline</h1><p className="mb-8 text-slate-300">Control plane only. Runs, firewall and evidence views are not implemented yet.</p><div className="flex gap-4"><button onClick={check} className="rounded bg-slate-700 px-4 py-2">Check backend</button><button onClick={create} disabled={!!session} className="rounded bg-cyan-700 px-4 py-2 disabled:opacity-50">Create synthetic session</button></div><p className="mt-5" aria-live="polite">{status}</p>{session&&<p className="mt-4 text-sm">Session: {session.session_id} · {session.domain}</p>}</main>;
}
