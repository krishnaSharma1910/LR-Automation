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
 * Appearance panel: light/dark and the colour palettes.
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

      <SheetContent className="w-[340px] gap-0">
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2 text-[15px]">
            <Palette className="size-[18px]" strokeWidth={1.7} />
            Customize
          </SheetTitle>
          <SheetDescription className="sr-only">
            Change the colour mode and palette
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
              Colour palette
            </h3>
            <div className="grid grid-cols-2 gap-2">
              {ACCENTS.map((option) => {
                const active = accent === option
                const { label, swatch, swatch2, note } = ACCENT_SWATCHES[option]

                return (
                  <button
                    key={option}
                    type="button"
                    onClick={() => setAccent(option)}
                    aria-pressed={active}
                    className={cn(
                      'group relative flex flex-col gap-2.5 rounded-2xl border p-2.5 text-left transition-all duration-200',
                      active
                        ? 'border-primary ring-primary/25 bg-primary/5 ring-3'
                        : 'border-border hover:border-foreground/20 hover:-translate-y-0.5 hover:shadow-sm',
                    )}
                  >
                    <span
                      className="relative h-12 overflow-hidden rounded-xl"
                      style={{
                        background: `linear-gradient(135deg, ${swatch} 0%, ${swatch} 45%, ${swatch2} 130%)`,
                      }}
                    >
                      <span className="absolute -right-3 -bottom-4 size-12 rounded-full bg-white/20" />
                      <span className="absolute right-5 -bottom-6 size-9 rounded-full bg-white/15" />
                      {active && (
                        <span className="absolute top-1.5 left-1.5 flex size-5 items-center justify-center rounded-full bg-white/95">
                          <Check className="size-3" style={{ color: swatch }} strokeWidth={3} />
                        </span>
                      )}
                    </span>
                    <span className="px-0.5 leading-tight">
                      <span className="block text-[13px] font-semibold">{label}</span>
                      <span className="text-muted-foreground block text-[11px]">{note}</span>
                    </span>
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
