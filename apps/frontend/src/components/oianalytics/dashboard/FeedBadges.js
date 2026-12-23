"use client";

import React from "react";
import { formatISTTime } from "@/lib/market";
import { dayLabel, useNowSeconds } from "./session";

const OI_LATE_S = 6 * 60;   // two 3-min readings missed
const PRICE_LATE_S = 60;    // the socket sends a frame whenever any index moves

function Badge({ tone = "", text, time, title }) {
  return (
    <span className={`feed ${tone}`} title={title}>
      <i />{text}
      {time && <small>{time}</small>}
    </span>
  );
}

/**
 * Price-feed status and the age of the OI numbers on screen. Ticks every second
 * on its own, so the charts below are not drawn again for it.
 */
export function FeedBadges({ clock, feed, data, atNow }) {
  const now = useNowSeconds();
  const today = data?.trade_date === clock.today;
  const age = (at) => (at && now ? now - new Date(at).getTime() / 1000 : 0);

  let price;
  if (!clock.ready) price = null;
  else if (!clock.open) price = { tone: "off", text: "Market closed" };
  else if (data?.session === "idle") price = { tone: "off", text: "No trading today" };
  else if (data?.session === "waiting") price = { tone: "off", text: "Waiting for today's data" };
  else if (!feed.connected) price = { tone: "warn", text: "Reconnecting prices" };
  else if (!feed.at) price = { tone: "off", text: "Connecting prices" };
  else if (feed.stale || age(feed.at) > PRICE_LATE_S) price = { tone: "warn", text: "Prices delayed" };
  else price = { text: feed.source ? `Live · ${feed.source}` : "Live" };

  let oi = null;
  if (data?.has_data && data.as_of) {
    const time = formatISTTime(new Date(data.as_of), data.live);
    const late = clock.open && atNow && today && age(data.as_of) > OI_LATE_S;
    oi = {
      tone: late ? "warn" : data.live ? "" : "off",
      text: late ? "OI data delayed" : data.live ? "OI live" : "OI data",
      time: today ? time : `${dayLabel(data.trade_date)}, ${time}`,
    };
  }
  return (
    <>
      {price && <Badge {...price} time={price.tone !== "off" && feed.at ? formatISTTime(feed.at, true) : null} title="Index price feed" />}
      {oi && <Badge {...oi} title="Time of the option chain these numbers are from (IST)" />}
    </>
  );
}
