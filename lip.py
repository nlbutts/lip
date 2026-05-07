#!/usr/bin/env python3
"""
Interrupt Monitor - Real-time visualization of interrupts per second per CPU core.
Usage: python3 interrupt_monitor.py [--interval SECONDS]
Press UP/DOWN to scroll, q to quit.
"""

import argparse
import curses
import time
import re
import sys
from pathlib import Path


class InterruptCollector:
    """Collects and parses /proc/interrupts to compute per-core rates."""

    def __init__(self):
        self._prev_data = {}
        self._prev_time = 0.0

    def _parse_interrupts(self):
        """Parse /proc/interrupts and return raw counts per interrupt per CPU."""
        try:
            content = Path("/proc/interrupts").read_text()
        except Exception as e:
            return {}

        lines = content.strip().split("\n")
        if not lines:
            return {}

        header = lines[0]
        cpu_matches = re.findall(r"CPU\d+", header)
        cpu_cores = [m for m in cpu_matches]
        num_cores = len(cpu_cores)

        data = {}
        for line in lines[1:]:
            if not line.strip():
                continue

            if line.startswith("Err:"):
                continue

            irq_match = re.match(r"^(\S+):\s*", line)
            if not irq_match:
                continue

            irq = irq_match.group(1)

            rest = line[irq_match.end():].strip()
            parts = rest.split()

            cpu_counts = []
            for i in range(num_cores):
                if i < len(parts) and parts[i].isdigit():
                    cpu_counts.append(int(parts[i]))
                else:
                    cpu_counts.append(0)

            extra = " ".join(parts[num_cores:]) if num_cores < len(parts) else ""

            if any(c > 0 for c in cpu_counts):
                data[irq] = {
                    "counts": cpu_counts,
                    "extra": extra
                }

        return data, cpu_cores

    def sample(self):
        """Sample current interrupt counts and compute rates vs previous sample."""
        now = time.time()
        data, cpu_cores = self._parse_interrupts()

        if not self._prev_data:
            self._prev_data = data
            self._prev_time = now
            return {}, cpu_cores

        dt = now - self._prev_time
        if dt <= 0:
            dt = 1.0

        rates = {}
        for irq, info in data.items():
            prev_info = self._prev_data.get(irq, {"counts": [0] * len(info["counts"])})
            prev_counts = prev_info["counts"]

            core_rates = []
            for i in range(len(info["counts"])):
                curr = info["counts"][i]
                prev = prev_counts[i] if i < len(prev_counts) else 0
                rate = (curr - prev) / dt
                core_rates.append(max(0, rate))

            total = sum(core_rates)
            rates[irq] = {
                "rates": core_rates,
                "total": total,
                "extra": info["extra"]
            }

        self._prev_data = data
        self._prev_time = now

        return rates, cpu_cores


class InterruptMonitor:
    def __init__(self, stdscr, interval=1.0):
        self.stdscr = stdscr
        self.interval = interval
        self.collector = InterruptCollector()
        self.scroll_offset = 0
        self.data = {}
        self.cpu_cores = []

    def run(self):
        curses.curs_set(0)
        self.stdscr.nodelay(True)
        self.stdscr.keypad(True)

        while True:
            self.data, self.cpu_cores = self.collector.sample()
            self._render()

            for _ in range(int(self.interval * 10)):
                key = self.stdscr.getch()
                if key == ord('q') or key == ord('Q'):
                    return
                elif key == curses.KEY_UP:
                    self.scroll_offset = max(0, self.scroll_offset - 1)
                elif key == curses.KEY_DOWN:
                    self.scroll_offset = min(len(self.data) - 1, self.scroll_offset + 1)
                elif key == curses.KEY_PPAGE:
                    self.scroll_offset = max(0, self.scroll_offset - 10)
                elif key == curses.KEY_NPAGE:
                    self.scroll_offset = min(len(self.data) - 1, self.scroll_offset + 10)
                elif key == ord('h'):
                    self.scroll_offset = 0
                elif key == ord('l'):
                    self.scroll_offset = max(0, len(self.data) - 1)
                time.sleep(0.1)

    def _render(self):
        height, width = self.stdscr.getmaxyx()

        header_rows = 4
        max_rows = height - header_rows - 1

        title = " Interrupt Monitor "
        subtitle = f" UP/DOWN: scroll | PGUP/PGDN: page | h: top | l: bottom | q: quit | Interval: {self.interval}s "

        col_width = 7
        desc_col_width = 35
        irq_col_width = 10

        num_cpu_cols = len(self.cpu_cores)
        total_width = irq_col_width + desc_col_width + num_cpu_cols * col_width + col_width

        if total_width > width:
            desc_col_width = max(20, width - irq_col_width - num_cpu_cols * col_width - col_width - 4)
            total_width = irq_col_width + desc_col_width + num_cpu_cols * col_width + col_width

        def fmt_cpu(val):
            if val == 0:
                return "-".rjust(col_width)
            return str(int(val)).rjust(col_width)

        def fmt_total(val):
            return str(int(val)).rjust(col_width)

        header = "IRQ".ljust(irq_col_width) + "Description".ljust(desc_col_width)
        for core in self.cpu_cores:
            header += core.rjust(col_width)
        header += "Total".rjust(col_width)

        separator = "-" * total_width

        sorted_irqs = sorted(self.data.items(), key=lambda x: (int(x[0]) if x[0].isdigit() else 999999, x[0]))

        visible_start = self.scroll_offset
        visible_end = min(visible_start + max_rows, len(sorted_irqs))

        self.stdscr.erase()

        self.stdscr.addstr(0, 0, title, curses.A_BOLD | curses.color_pair(1))
        self.stdscr.addstr(1, 0, header, curses.A_BOLD | curses.color_pair(2))
        self.stdscr.addstr(2, 0, separator, curses.color_pair(2))

        for idx, (irq, info) in enumerate(sorted_irqs[visible_start:visible_end]):
            row = header_rows + idx
            if row >= height - 1:
                break

            irq_display = irq.ljust(irq_col_width)[:irq_col_width]
            desc_display = (info.get("extra", "") or "")[:desc_col_width].ljust(desc_col_width)

            line = irq_display + desc_display
            for rate in info["rates"]:
                line += fmt_cpu(rate)
            line += fmt_total(info["total"])

            if idx == 0:
                self.stdscr.addstr(row, 0, line, curses.A_REVERSE)
            else:
                self.stdscr.addstr(row, 0, line)

        self.stdscr.addstr(height - 1, 0, subtitle.ljust(width - 1), curses.A_DIM)

        self.stdscr.noutrefresh()
        curses.doupdate()


def run_text_mode(interval, show_all=False):
    """Text mode for non-interactive terminals."""
    collector = InterruptCollector()
    print("Collecting interrupt data... (Ctrl+C to stop)")

    while True:
        data, cpu_cores = collector.sample()
        if not data:
            time.sleep(interval)
            continue

        print("\n" + "=" * 120)
        print(f" Interrupts per second per CPU core ".center(120))
        print("=" * 120)

        col_width = 7
        desc_col_width = 35
        irq_col_width = 10
        total_col_width = 7

        def fmt_cpu(val):
            if val == 0:
                return "-".rjust(col_width)
            return str(int(val)).rjust(col_width)

        header = "IRQ".ljust(irq_col_width) + "Description".ljust(desc_col_width)
        for core in cpu_cores:
            header += core.rjust(col_width)
        header += "Total".rjust(total_col_width)
        print(header)

        sep_width = irq_col_width + desc_col_width + len(cpu_cores) * col_width + total_col_width
        print("-" * sep_width)

        sorted_irqs = sorted(data.items(), key=lambda x: (int(x[0]) if x[0].isdigit() else 999999, x[0]))

        display_irqs = sorted_irqs if show_all else [x for x in sorted_irqs if x[1]["total"] > 0]
        limit = len(display_irqs) if show_all else min(30, len(display_irqs))

        for irq, info in display_irqs[:limit]:
            total = int(info["total"])
            desc = (info.get("extra", "") or "")[:desc_col_width]

            line = irq.ljust(irq_col_width) + desc.ljust(desc_col_width)
            for rate in info["rates"]:
                line += fmt_cpu(rate)
            line += str(total).rjust(total_col_width)
            print(line)

        if show_all:
            print(f"\n[Showing all {len(display_irqs)} interrupts]")
        else:
            non_zero = len([x for x in sorted_irqs if x[1]["total"] > 0])
            print(f"\n[Showing top {limit} of {non_zero} non-zero interrupts. Use --all to see all]")

        print(f"Next update in {interval}s... (Ctrl+C to stop)")

        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(description="Interrupt Monitor")
    parser.add_argument("--interval", type=float, default=1.0,
                        help="Update interval in seconds (default: 1.0)")
    parser.add_argument("--text", action="store_true",
                        help="Text mode (no curses, just print)")
    parser.add_argument("--all", action="store_true",
                        help="Show all interrupts including zero rates (text mode only)")
    args = parser.parse_args()

    if args.text or not sys.stdout.isatty():
        run_text_mode(args.interval, args.all)
    else:
        def curses_wrapper(stdscr):
            curses.start_color()
            curses.init_pair(1, curses.COLOR_CYAN, curses.COLOR_BLACK)
            curses.init_pair(2, curses.COLOR_WHITE, curses.COLOR_BLACK)
            monitor = InterruptMonitor(stdscr, args.interval)
            monitor.run()

        curses.wrapper(curses_wrapper)


if __name__ == "__main__":
    main()