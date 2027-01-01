"use client";

import React, { useMemo } from 'react';
import { Picker } from '@/components/oianalytics/dashboard/Picker';
import { expiryText } from '../utils/buildupEngine';
import { istDay } from '../utils/rawCache';
import './expiry.css';

const FACE = (
  <>
    <svg className="pk-cal" viewBox="0 0 24 24" aria-hidden="true">
      <rect x="3.5" y="5" width="17" height="15.5" rx="3" />
      <path d="M3.5 10h17M8 2.8v3.7M16 2.8v3.7" />
    </svg>
    <span className="pk-lbl">Expiry</span>
  </>
);

/** "05JAN2027" as a row of the list: its calendar leaf, weekday and the days to go. */
function row(e) {
  const title = expiryText(e);
  const [day, month] = title.split(' ');
  const at = Date.parse(`${title} UTC`);
  const o = { value: e, title, face: FACE };
  if (Number.isNaN(at)) return o;
  const left = Math.round((at - Date.parse(istDay())) / 864e5);
  return {
    ...o,
    sub: new Date(at).toLocaleDateString('en-IN', { weekday: 'long', timeZone: 'UTC' }),
    note: left < 0 ? 'Expired' : left === 0 ? 'Today' : left === 1 ? 'Tomorrow' : `${left} days left`,
    tile: (
      <span className="pk-day" aria-hidden="true">
        <i>{month}</i>
        <b>{day}</b>
      </span>
    ),
  };
}

/** Which expiry the page shows: the picker of the OI dashboard in this page's look. */
export function ExpiryBox({ value, expiries, onChange }) {
  const options = useMemo(() => (expiries.length ? expiries.map(row) : [{ value: '', title: '…', face: FACE }]), [expiries]);
  return <Picker label="Expiry" className="bd-exp" value={value} options={options} onChange={onChange} />;
}
