import * as React from "react"
import { cn } from "cn"
import { useKlassisch } from "@/hooks/useAnsicht"

function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  // Design „Klassisch“: etwas höher, dunkles Feld auf dunklem Grund wie vor dem Redesign
  const klassisch = useKlassisch()
  return (
    <input
      type={type}
      data-slot="input"
      className={cn(
        "h-8 w-full min-w-0 rounded-lg border border-input bg-transparent px-2.5 py-1 text-base transition-colors outline-none file:inline-flex file:h-6 file:border-0 file:bg-transparent file:text-sm file:font-medium file:text-foreground placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:cursor-not-allowed disabled:bg-input/50 disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20 md:text-sm dark:bg-input/30 dark:disabled:bg-input/80 dark:aria-invalid:border-destructive/50 dark:aria-invalid:ring-destructive/40",
        klassisch && "h-9 px-3 py-2 dark:bg-slate-700 dark:text-slate-100 focus-visible:border-blue-500 focus-visible:ring-2 focus-visible:ring-blue-500/40",
        className
      )}
      {...props}
    />
  )
}

export { Input }
