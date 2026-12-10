import * as React from "react";
import { ResponsiveContainer } from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export const CHART_TOOLTIP_STYLE: React.CSSProperties = {
  backgroundColor: "var(--surface)",
  borderColor: "var(--border)",
  fontSize: 11,
  fontFamily: "JetBrains Mono, monospace",
};

export const CHART_AXIS_TICK = {
  fontSize: 10,
  fill: "var(--muted)",
};

export function ChartCard({
  title,
  headerRight,
  heightClass = "h-48",
  children,
  footer,
}: {
  title: React.ReactNode;
  headerRight?: React.ReactNode;
  heightClass?: string;
  children: React.ReactElement;
  footer?: React.ReactNode;
}) {
  return (
    <Card>
      <CardHeader className="py-2 flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle>{title}</CardTitle>
        {headerRight}
      </CardHeader>
      <CardContent className="p-3 space-y-2">
        <div className={`${heightClass} w-full`}>
          <ResponsiveContainer width="100%" height="100%">
            {children}
          </ResponsiveContainer>
        </div>
        {footer}
      </CardContent>
    </Card>
  );
}
