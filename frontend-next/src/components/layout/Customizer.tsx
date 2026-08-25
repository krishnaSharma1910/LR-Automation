import { Check, Moon, Palette, Sun } from 'lucide-react'
import { useRef } from 'react'

import { Button } from '@/components/ui/button'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from '@/components/ui/sheet'
import { ACCENTS, ACCENT_SWATCHES, THEMES, useTheme } from '@/theme/theme-context'
import { cn } from '@/lib/utils'

/**
 * Appearance panel: light/dark and the three accents.
 *
 * Both settings are per-browser, which the footnote says out
 * loud - otherwise it reads like an account setting that
 * colleagues would also see.
 */
export function Customizer() {
  const { theme, accent, setTheme, setAccent } = useTheme()
  const modeRefs = useRef<Record<string, HTMLButtonElement | null>>({})

  return (
    <Sheet>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="size-9 rounded-xl"
          aria-label="Customize appearance"
          title="Customize appearance"
        >
          <Palette className="size-[18px]" strokeWidth={1.7} />
        </Button>
      </SheetTrigger>

      <SheetContent className="w-[320px] gap-0">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2 text-[15px]">
            <Palette className="size-[18px]" strokeWidth={1.7} />
            Customize
          </SheetTitle>
          <SheetDescription className="sr-only">
            Change the colour mode and accent colour
          </SheetDescription>
        </SheetHeader>

        <div className="space-y-7 px-4 py-2">
          <section className="space-y-2.5">
            <h3 className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase">
              Mode
            </h3>
            <div className="grid grid-cols-2 gap-2">
              {THEMES.map((option) => {
                const Icon = option === 'light' ? Sun : Moon
                const active = theme === option

                return (
                  <button
                    key={option}
                    type="button"
                    ref={(node) => {
                      modeRefs.current[option] = node
                    }}
                    onClick={() => setTheme(option, modeRefs.current[option])}
                    className={cn(
                      'flex items-center justify-center gap-2 rounded-xl border px-3 py-2.5 text-[13px] font-medium capitalize transition-colors',
                      active
                        ? 'border-primary bg-primary/10 text-primary'
                        : 'border-border text-muted-foreground hover:bg-muted',
                    )}
                  >
                    <Icon className="size-4" strokeWidth={1.7} />
                    {option}
                  </button>
                )
              })}
            </div>
          </section>

          <section className="space-y-2.5">
            <h3 className="text-muted-foreground text-[11px] font-medium tracking-wide uppercase">
              Accent colour
            </h3>
            <div className="space-y-1.5">
              {ACCENTS.map((option) => {
                const active = accent === option

                return (
                  <button
                    key={option}
                    type="button"
                    onClick={() => setAccent(option)}
                    className={cn(
                      'flex w-full items-center gap-3 rounded-xl border px-3 py-2.5 text-[13px] font-medium transition-colors',
                      active
                        ? 'border-primary bg-primary/10'
                        : 'border-border hover:bg-muted',
                    )}
                  >
                    <span
                      className="size-4 shrink-0 rounded-full"
                      style={{ background: ACCENT_SWATCHES[option].swatch }}
                    />
                    <span className="flex-1 text-left">
                      {ACCENT_SWATCHES[option].label}
                    </span>
                    {active && <Check className="text-primary size-4" />}
                  </button>
                )
              })}
            </div>
          </section>

          <p className="text-muted-foreground text-[12px] leading-relaxed">
            Your choices are saved in this browser only - they don't change what
            anyone else sees.
          </p>
        </div>
      </SheetContent>
    </Sheet>
  )
}
