'use client';

import { useApiQuery } from '@/lib/api/hooks';
import type { GoogleCalendarEvent } from '@/lib/api/types';

/** The shape the calendar UI draws. */
export type CalendarEvent = {
  id: string;
  title: string;
  date: string; // YYYY-MM-DD, local time
  time: string; // HH:MM, local time ("00:00" for all-day)
  calendar: string; // which account the event came from
  duration: number; // minutes (0 for all-day)
  allDay: boolean;
};

export type CalendarEventsState = {
  events: CalendarEvent[];
  calendars: string[];
  loading: boolean;
  error: string | null;
};

const pad = (value: number) => String(value).padStart(2, '0');
const toDateKey = (date: Date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

/** Convert one Google event (via our API) into the UI's CalendarEvent. */
export function toUiEvent(event: GoogleCalendarEvent, calendar: string): CalendarEvent {
  const title = event.summary ?? '(No title)';

  if (event.start.dateTime && event.end.dateTime) {
    const start = new Date(event.start.dateTime);
    const end = new Date(event.end.dateTime);
    return {
      id: event.id,
      title,
      calendar,
      allDay: false,
      date: toDateKey(start),
      time: `${pad(start.getHours())}:${pad(start.getMinutes())}`,
      duration: Math.round((end.getTime() - start.getTime()) / 60_000),
    };
  }

  return {
    id: event.id,
    title,
    calendar,
    allDay: true,
    date: event.start.date ?? '',
    time: '00:00',
    duration: 0,
  };
}

export function useCalendarEvents(timeMin: string, timeMax: string): CalendarEventsState {
  const query = useApiQuery(`calendar-events|${timeMin}|${timeMax}`, async (api) => {
    const accounts = await api.getEmailAccounts();
    const googleAccounts = accounts.filter((account) => account.provider === 'gmail');

    // Ask for every connected Google account at the same time. One account
    // failing (e.g. missing the calendar scope) shouldn't hide the others.
    const results = await Promise.allSettled(
      googleAccounts.map(async (account) => {
        const events = await api.getGoogleCalendarEvents(account.id, timeMin, timeMax);
        return events.map((event) => toUiEvent(event, account.email_account));
      }),
    );

    // A Map keyed by id drops duplicates (same meeting on two accounts).
    const events = new Map<string, CalendarEvent>();
    let error: string | null = null;
    for (const settled of results) {
      if (settled.status === 'fulfilled') {
        settled.value.forEach((event) => events.set(event.id, event));
      } else {
        error = settled.reason instanceof Error ? settled.reason.message : 'Could not load events.';
      }
    }

    return {
      events: [...events.values()],
      calendars: googleAccounts.map((account) => account.email_account),
      error,
    };
  });

  return {
    events: query.data?.events ?? [],
    calendars: query.data?.calendars ?? [],
    // Also "loading" before Clerk is ready, when the query hasn't started yet.
    loading: query.isLoading || (!query.data && !query.error),
    error: query.error?.message ?? query.data?.error ?? null,
  };
}
