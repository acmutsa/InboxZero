'use client';

import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, CalendarDays } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Calendar } from '@/components/ui/calendar';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog';
import calendarStyles from '@/components/profile/WorkspaceCalendar.module.css';
import dialogStyles from '@/components/ui/PreviewDialog.module.css';
import inboxStyles from '@/components/InboxPanel.module.css';
import { useCalendarEvents, type CalendarEvent } from '@/hooks/useCalendarEvents';
import { demoMode } from '@/lib/auth-config';

// Demo mode keeps the fixed Figma sample date; real mode uses today.
// A function (not a constant) so "today" is current on every render, even
// if the tab stays open past midnight.
const getToday = () => (demoMode ? new Date(2026, 9, 16, 12) : new Date());
const dateKey = (date: Date) =>
  `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
const addDays = (date: Date, amount: number) =>
  new Date(date.getFullYear(), date.getMonth(), date.getDate() + amount, 12);
const monthLabel = (date: Date) =>
  date.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
const hourLabel = (hour: number) =>
  hour === 12 ? 'Noon' : `${hour % 12 || 12} ${hour >= 12 ? 'PM' : 'AM'}`;

export default function WorkspaceCalendar() {
  const scrollRef = useRef<HTMLDivElement>(null);
  const today = getToday();
  const [date, setDate] = useState(getToday);
  const [view, setView] = useState('Week');
  const [hidden, setHidden] = useState<string[]>([]);
  const [selected, setSelected] = useState<CalendarEvent | null>(null);
  const weekStart = addDays(date, -date.getDay());
  const days =
    view === 'Day'
      ? [date]
      : Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const monthStart = new Date(date.getFullYear(), date.getMonth(), 1, 12);
  const monthDays = Array.from(
    {
      length:
        35 +
        (new Date(date.getFullYear(), date.getMonth() + 1, 0).getDate() +
          monthStart.getDay() >
        35
          ? 7
          : 0),
    },
    (_, i) => addDays(monthStart, i - monthStart.getDay()),
  );
  // The visible range, from midnight on the first day to midnight after the last.
  const rangeDays = view === 'Month' ? monthDays : days;
  const firstDay = rangeDays[0];
  const lastDay = rangeDays[rangeDays.length - 1];
  const timeMin = new Date(firstDay.getFullYear(), firstDay.getMonth(), firstDay.getDate()).toISOString();
  const timeMax = new Date(lastDay.getFullYear(), lastDay.getMonth(), lastDay.getDate() + 1).toISOString();
  const { events, calendars, loading, error } = useCalendarEvents(timeMin, timeMax);
  const visibleEvents = events.filter(
    (event) => !hidden.includes(event.calendar),
  );
  const title =
    view === 'Month'
      ? monthLabel(date)
      : view === 'Day'
        ? date.toLocaleDateString('en-US', {
            weekday: 'long',
            month: 'long',
            day: 'numeric',
            year: 'numeric',
          })
        : new Intl.DateTimeFormat('en-US', {
            month: 'long',
            day: 'numeric',
            year: 'numeric',
          }).formatRange(weekStart, addDays(weekStart, 6));

  useEffect(() => {
    const scroller = scrollRef.current;
    if (scroller) scroller.scrollTop = view === 'Month' ? 0 : 8 * 84;
  }, [view]);

  function navigate(direction: number) {
    setDate(
      view === 'Month'
        ? new Date(date.getFullYear(), date.getMonth() + direction, 1, 12)
        : addDays(date, direction * (view === 'Week' ? 7 : 1)),
    );
  }
  function eventButton(event: CalendarEvent, timed = false) {
    const [hour, minute] = event.time.split(':').map(Number);
    const end = hour * 60 + minute + event.duration;
    const formatTime = (minutes: number) => {
      const ofDay = minutes % 1440; // wrap events that end after midnight
      return {
        clock: `${Math.floor(ofDay / 60) % 12 || 12}:${String(ofDay % 60).padStart(2, '0')}`,
        period: ofDay >= 720 ? 'PM' : 'AM',
      };
    };
    const startTime = formatTime(hour * 60 + minute);
    const endTime = formatTime(end);
    // Only share one AM/PM when both ends have the same one ("9:00–10:00 AM").
    const timeRange = event.allDay
      ? 'All day'
      : startTime.period === endTime.period
        ? `${startTime.clock}–${endTime.clock} ${endTime.period}`
        : `${startTime.clock} ${startTime.period}–${endTime.clock} ${endTime.period}`;
    return (
      <button
        className={`${calendarStyles['calendar-event']}${timed ? ` ${calendarStyles['calendar-event-timed']}` : ""}${timed && event.duration <= 30 ? ` ${calendarStyles['calendar-event-compact']}` : ""}`}
        data-calendar={event.calendar}
        style={
          timed
            ? {
                top: `${(minute / 60) * 100}%`,
                height: `${(event.duration / 60) * 84 - 4}px`,
              }
            : undefined
        }
        key={event.id}
        onClick={() => setSelected(event)}
        aria-label={`${event.title}, ${event.time}, ${event.duration} minutes, ${event.calendar}`}
      >
        <span>{timeRange}</span>
        <strong>{event.title}</strong>
      </button>
    );
  }

  return (
    <>
      <div className={`${inboxStyles['workspace-heading']} ${calendarStyles['calendar-heading']}`}>
        <div>
          <h2>My Calendar</h2>
          <p>A little space for everything on your schedule.</p>
        </div>
      </div>
      <div className={calendarStyles['calendar-layout']}>
        <aside className={calendarStyles['calendar-sidebar']}>
          <Card className={calendarStyles['mini-calendar']}>
            <Calendar
              mode="single"
              required
              selected={date}
              onSelect={setDate}
              month={date}
              onMonthChange={setDate}
              today={today}
              showOutsideDays={false}
              className={calendarStyles['workspace-date-picker']}
            />
          </Card>
          {[['My calendars', ...calendars]].map(([heading, ...items]) => (
            <Card className={calendarStyles['calendar-list']} key={heading}>
              <h3>{heading}</h3>
              {items.map((item) => (
                <Label key={item}>
                  <Checkbox
                    checked={!hidden.includes(item)}
                    onCheckedChange={(checked) =>
                      setHidden((previous) =>
                        checked
                          ? previous.filter((value) => value !== item)
                          : [...previous, item],
                      )
                    }
                  />
                  {item}
                </Label>
              ))}
            </Card>
          ))}
        </aside>
        <div className={calendarStyles['calendar-main']}>
          <div className={calendarStyles['calendar-range']}>
            <div className={calendarStyles['calendar-period']}>
              <h3>{monthLabel(date)}</h3>
              <div className={calendarStyles['calendar-period-controls']}>
                <Button
                  variant="outline"
                  size="icon-sm"
                  aria-label="Previous period"
                  onClick={() => navigate(-1)}
                >
                  <ChevronLeft />
                </Button>
                <Button variant="outline" onClick={() => setDate(getToday())}>
                  Today
                </Button>
                <Button
                  variant="outline"
                  size="icon-sm"
                  aria-label="Next period"
                  onClick={() => navigate(1)}
                >
                  <ChevronRight />
                </Button>
              </div>
            </div>
            <div className={calendarStyles['calendar-actions']}>
              <ToggleGroup
                type="single"
                value={view}
                onValueChange={(value) => {
                  if (value) setView(value);
                }}
                variant="outline"
                className={calendarStyles['calendar-view-toggle']}
                aria-label="Calendar view"
              >
                {['Day', 'Week', 'Month'].map((label) => (
                  <ToggleGroupItem
                    key={label}
                    value={label}
                    aria-label={`${label} view`}
                  >
                    {label}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </div>
          </div>
          <div className={calendarStyles['calendar-caption']}>
            <span>
              <CalendarDays aria-hidden="true" />
              {title}
            </span>
            <span aria-live="polite">
              {loading ? 'Loading events…' : (error ?? 'Local time')}
            </span>
          </div>
          <div
            ref={scrollRef}
            className={`${calendarStyles['calendar-scroll']}${view !== "Month" ? ` ${calendarStyles['calendar-time-scroll']}` : ""}`}
            tabIndex={0}
            role="region"
            aria-label={`${view} calendar, local time`}
          >
            {view === 'Month' ? (
              <div className={calendarStyles['month-grid']}>
                {['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'].map(
                  (day) => (
                    <strong key={day}>{day}</strong>
                  ),
                )}
                {monthDays.map((day) => (
                  <div
                    className={day.getMonth() !== date.getMonth() ? calendarStyles['outside-month'] : ""}
                    key={dateKey(day)}
                  >
                    <button
                      onClick={() => {
                        setDate(day);
                        setView('Day');
                      }}
                    >
                      {day.getDate()}
                    </button>
                    {visibleEvents
                      .filter((event) => event.date === dateKey(day))
                      .map((event) => eventButton(event))}
                  </div>
                ))}
              </div>
            ) : (
              <div
                className={`${calendarStyles['week-grid']} ${view === "Day" ? calendarStyles['day-grid'] : ""}`}
                style={{
                  gridTemplateColumns: `60px repeat(${days.length}, minmax(0, 1fr))`,
                }}
              >
                <div className={calendarStyles['calendar-day-label']}>Time</div>
                {days.map((day) => (
                  <div
                    className={calendarStyles['calendar-day-label']}
                    key={dateKey(day)}
                    data-today={dateKey(day) === dateKey(today)}
                  >
                    <span>
                      {day.toLocaleDateString('en-US', { weekday: 'short' })}
                    </span>
                    <strong>{day.getDate()}</strong>
                  </div>
                ))}
                {Array.from({ length: 24 }, (_, i) => i).map((hour) => (
                  <div className={calendarStyles['time-row']} key={hour}>
                    <div className={calendarStyles['hour-label']}>{hourLabel(hour)}</div>
                    {days.map((day) => (
                      <div
                        className={calendarStyles['time-cell']}
                        data-weekend={day.getDay() === 0 || day.getDay() === 6}
                        key={dateKey(day)}
                      >
                        {visibleEvents
                          .filter(
                            (event) =>
                              event.date === dateKey(day) &&
                              (event.allDay
                                ? hour === 0
                                : Number(event.time.split(':')[0]) === hour),
                          )
                          .map((event) => eventButton(event, !event.allDay))}
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
      <Dialog
        open={selected !== null}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
      >
        <DialogContent className={dialogStyles['preview-dialog']}>
          <DialogTitle>{selected?.title}</DialogTitle>
          <DialogDescription>
            {selected?.allDay
              ? `${selected.date} · All day`
              : `${selected?.date} · ${selected?.time} · ${selected?.duration} minutes`}
          </DialogDescription>
          <p>{selected?.calendar}</p>
          <Button onClick={() => setSelected(null)}>Done</Button>
        </DialogContent>
      </Dialog>
    </>
  );
}
