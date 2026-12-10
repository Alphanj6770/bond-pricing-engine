import * as React from "react";
import { Card, CardContent } from "@/components/ui/card";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";

export function MetricCard({
  title,
  icon,
  tooltip,
  children,
}: {
  title: string;
  icon: React.ReactNode;
  tooltip?: string;
  children: React.ReactNode;
}) {
  return (
    <Card>
      <CardContent className="p-3.5 space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-muted">{title}</span>
          {tooltip ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="cursor-help">{icon}</span>
              </TooltipTrigger>
              <TooltipContent>{tooltip}</TooltipContent>
            </Tooltip>
          ) : (
            icon
          )}
        </div>
        {children}
      </CardContent>
    </Card>
  );
}
