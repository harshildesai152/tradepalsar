import { SignalsDashboard } from "@/components/pages/SignalsDashboard";

export const metadata = {
  title: "Orbit — Signals Broadcast Control Center",
  description: "Set automated target triggers and monitor real-time signal dispatches.",
};

export default function SignalsPage() {
  return <SignalsDashboard />;
}
