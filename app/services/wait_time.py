from typing import Tuple


def calculate_wait_time_minutes(
    people_ahead: int,
    avg_service_time_mins: int = 3,
    active_counters_count: int = 1
) -> Tuple[int, str]:
    """
    Calculates estimated wait time in minutes and formatted string.
    Formula: (People Ahead * Avg Service Time) / Active Counters
    """
    counters = max(1, active_counters_count)
    total_minutes = max(1, round((people_ahead * avg_service_time_mins) / counters))
    return total_minutes, f"~{total_minutes} min"


def calculate_queue_velocity(completed_tokens_last_30m: int) -> str:
    """
    Calculates queue velocity rate (tokens served per 10 mins).
    """
    rate = round(completed_tokens_last_30m / 3.0)
    return f"{rate} / 10 min"
