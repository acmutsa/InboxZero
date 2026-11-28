'use client';

import { useEffect, useState } from 'react';
import { useAuth } from '@clerk/nextjs';
import { apiGet } from '@/lib/api';
import { demoMode } from '@/lib/auth-config';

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

// Shapes the Python API sends back (FastAPI uses the Pydantic aliases).
type ApiEventTime = { dateTime: string | null; date: string | null };
type ApiEvent = { id: string; summary: string | null; start: ApiEventTime; end: ApiEventTime };
type ApiEmailAccount = { id: string; email_account: string; provider: string };

const JWT_TEMPLATE = process.env.NEXT_PUBLIC_CLERK_JWT_TEMPLATE;

const pad = (value: number) => String(value).padStart(2, '0');
const toDateKey = (date: Date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;

/** Convert one Google event (via our API) into the UI's CalendarEvent. */
export function toUiEvent(event: ApiEvent, calendar: string): CalendarEvent {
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

function useGoogleCalendarEvents(timeMin: string, timeMax: string): CalendarEventsState {
  const { getToken } = useAuth();
  const rangeKey = `${timeMin}|${timeMax}`;
  const [result, setResult] = useState<{
    rangeKey: string;
    events: CalendarEvent[];
    calendars: string[];
    error: string | null;
  } | null>(null);

  useEffect(() => {
    const controller = new AbortController();

    async function load() {
      try {
        const token = await getToken(JWT_TEMPLATE ? { template: JWT_TEMPLATE } : undefined);
        const accounts = await apiGet<ApiEmailAccount[]>(
          '/api/email-accounts/find-all',
          token,
          controller.signal,
        );
        const googleAccounts = accounts.filter((account) => account.provider === 'gmail');

        // Ask for every connected Google account at the same time.
        const results = await Promise.allSettled(
          googleAccounts.map(async (account) => {
            const query = new URLSearchParams({
              account_id: account.id,
              time_min: timeMin,
              time_max: timeMax,
            });
            const events = await apiGet<ApiEvent[]>(
              `/auth/google/calendar/events?${query}`,
              token,
              controller.signal,
            );
            return events.map((event) => toUiEvent(event, account.email_account));
          }),
        );
        if (controller.signal.aborted) return;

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

        setResult({
          rangeKey: `${timeMin}|${timeMax}`,
          events: [...events.values()],
          calendars: googleAccounts.map((account) => account.email_account),
          error,
        });
      } catch (error) {
        if (controller.signal.aborted) return;
        setResult({
          rangeKey: `${timeMin}|${timeMax}`,
          events: [],
          calendars: [],
          error: error instanceof Error ? error.message : 'Could not load events.',
        });
      }
    }

    load();
    return () => controller.abort();
  }, [getToken, timeMin, timeMax]);

  return {
    events: result?.events ?? [],
    calendars: result?.calendars ?? [],
    loading: result?.rangeKey !== rangeKey,
    error: result?.rangeKey === rangeKey ? result.error : null,
  };
}

// Demo mode has no Clerk login, so it keeps showing the sample week.
const sampleEvents: CalendarEvent[] = [
  { id: '1', title: 'Project review', date: '2026-10-12', time: '10:00', calendar: 'Work · Studio', duration: 60, allDay: false },
  { id: '2', title: 'Focus time', date: '2026-10-13', time: '13:00', calendar: 'Personal', duration: 60, allDay: false },
  { id: '3', title: 'Design sync', date: '2026-10-14', time: '14:00', calendar: 'Work · Studio', duration: 60, allDay: false },
  { id: '4', title: 'Studio catch-up', date: '2026-10-16', time: '10:00', calendar: 'Work · Studio', duration: 30, allDay: false },
];

function useSampleEvents(): CalendarEventsState {
  return {
    events: sampleEvents,
    calendars: ['Personal', 'Work · Studio'],
    loading: false,
    error: null,
  };
}

// demoMode never changes while the app runs, so picking the hook once is safe.
export const useCalendarEvents: (timeMin: string, timeMax: string) => CalendarEventsState =
  demoMode ? useSampleEvents : useGoogleCalendarEvents;
