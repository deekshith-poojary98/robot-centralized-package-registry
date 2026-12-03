"""
Main crawler script that orchestrates the discovery and indexing process.
"""

import sys
import os
import json
import time
from pathlib import Path
from threading import Thread, Lock
from queue import Queue
from datetime import datetime
from typing import Optional

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / '.env')
load_dotenv(Path(__file__).parent.parent / '.env.local')

from backend.pypi_scanner import PyPIScanner
from backend.detector import RFDetector
from backend.storage import Storage
import requests


class CrawlRunTracker:
    """Thread-safe helper that persists crawl progress for the admin panel."""

    def __init__(self, storage: Storage, run_id: int):
        self.storage = storage
        self.run_id = run_id
        self._lock = Lock()
        self._last_progress_log_at = 0
        self._last_progress_processed = 0

    def set_phase(self, phase: str, message: Optional[str] = None, level: str = 'info'):
        self.storage.update_crawl_run(self.run_id, current_phase=phase)
        if message:
            self.storage.add_crawl_event(
                self.run_id, message, level=level, phase=phase
            )

    def log(self, message: str, *, level: str = 'info', phase: Optional[str] = None):
        self.storage.add_crawl_event(
            self.run_id, message, level=level, phase=phase
        )

    def update_counts(self, **fields):
        self.storage.update_crawl_run(self.run_id, **fields)

    def maybe_log_progress(
        self,
        *,
        processed: int,
        total: int,
        detected: int,
        skipped: int,
        every_n: int = 25,
    ):
        """Throttle progress events so the timeline stays readable."""
        now = time.time()
        with self._lock:
            should_log = (
                processed == total
                or processed - self._last_progress_processed >= every_n
                or now - self._last_progress_log_at >= 30
            )
            if not should_log:
                return
            self._last_progress_processed = processed
            self._last_progress_log_at = now

        self.update_counts(
            packages_processed=processed,
            packages_detected=detected,
            packages_skipped=skipped,
        )
        self.log(
            f'Progress: {processed}/{total} analyzed '
            f'({detected} detected, {skipped} skipped)',
            phase='analyzing',
        )


def main():
    """Main crawler function."""
    print("=" * 60)
    print("Robot Framework Library Registry - Phase 1 Crawler")
    print("=" * 60)
    print()

    storage = Storage()
    num_workers = min(os.cpu_count() or 4, 8)
    run_id = storage.start_crawl_run(
        workers=num_workers,
        library_count_before=storage.get_library_count(),
    )
    tracker = CrawlRunTracker(storage, run_id)
    print(f"Crawl run #{run_id} started (visible in /admin → Crawls)\n")

    scanner = PyPIScanner(rate_limit_delay=1.0)

    # Off by default — debug dumps are large and fill disk on servers.
    # Opt in with CRAWL_WRITE_DEBUG=1 (or true/yes).
    write_debug = os.getenv('CRAWL_WRITE_DEBUG', '').strip().lower() in (
        '1', 'true', 'yes',
    )
    debug_file = None
    debug_data = []
    debug_lock = Lock()
    if write_debug:
        debug_file = (
            f"debug_packages_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )

    try:
        tracker.set_phase(
            'discovering',
            'Discovering potential Robot Framework libraries from PyPI…',
        )
        print("Step 1: Discovering potential Robot Framework libraries from PyPI...")
        print("-" * 60)

        potential_packages = scanner.discover_potential_libraries(limit_per_pattern=1000)
        print(f"\nFound {len(potential_packages)} potential packages to analyze")
        print()

        tracker.update_counts(packages_discovered=len(potential_packages))
        tracker.set_phase(
            'analyzing',
            f'Found {len(potential_packages)} candidates; starting analysis '
            f'with {num_workers} workers',
        )

        print("Step 2: Analyzing packages and detecting RF libraries...")
        print("-" * 60)
        print(f"Analyzing {len(potential_packages)} packages using parallel workers...")

        detected_count = [0]
        skipped_count = [0]
        processed_count = [0]
        error_count = [0]
        skipped_packages: list[dict[str, str]] = []
        count_lock = Lock()

        failed_downloads = []
        failed_downloads_lock = Lock()

        def record_skip(package_name: str, reason: str) -> None:
            with count_lock:
                skipped_count[0] += 1
                skipped_packages.append({
                    'name': package_name,
                    'reason': reason,
                })

        def analyze_package_worker(package_queue: Queue, worker_id: int):
            worker_scanner = PyPIScanner(rate_limit_delay=0.5)
            worker_detector = RFDetector()
            worker_storage = Storage()

            while True:
                try:
                    package_name = package_queue.get(timeout=5)
                except Exception:
                    break

                try:
                    with count_lock:
                        processed_count[0] += 1
                        current_num = processed_count[0]
                        total = len(potential_packages)
                        detected = detected_count[0]
                        skipped = skipped_count[0]

                    print(
                        f"  🔹 Worker {worker_id}: "
                        f"[{current_num}/{total}] Analyzing: {package_name}"
                    )
                    tracker.maybe_log_progress(
                        processed=current_num,
                        total=total,
                        detected=detected,
                        skipped=skipped,
                    )

                    package_info = worker_scanner.get_package_info(package_name)

                    if not package_info:
                        print(
                            f"  🔹 Worker {worker_id}: ⚠️  "
                            f"Could not fetch package info for {package_name}"
                        )
                        with count_lock:
                            error_count[0] += 1
                        record_skip(package_name, 'fetch_failed')
                        package_queue.task_done()
                        continue

                    if package_info.get('downloads_total') is None:
                        with failed_downloads_lock:
                            failed_downloads.append(package_name)

                    if write_debug:
                        with debug_lock:
                            debug_data.append({
                                'package_name': package_name,
                                'fetched_at': datetime.now().isoformat(),
                                'package_info': package_info,
                            })

                    is_rf_library = worker_detector.detect_from_metadata(package_info)
                    confidence = worker_detector.get_confidence_score(package_info)

                    if is_rf_library:
                        if worker_storage.is_excluded(package_name):
                            print(
                                f"  🔹 Worker {worker_id}: ⏭️  "
                                f"{package_name} - Excluded"
                            )
                            record_skip(package_name, 'excluded')
                        else:
                            package_info['confidence_score'] = confidence
                            success = worker_storage.add_library(package_info)

                            if success:
                                print(
                                    f"  🔹 Worker {worker_id}: ✅ {package_name} "
                                    f"- RF library (confidence: {confidence:.2f})"
                                )
                                with count_lock:
                                    detected_count[0] += 1
                            else:
                                print(
                                    f"  🔹 Worker {worker_id}: ❌ {package_name} "
                                    f"- Failed to save"
                                )
                                with count_lock:
                                    error_count[0] += 1
                                record_skip(package_name, 'save_failed')
                                tracker.log(
                                    f'Failed to save {package_name}',
                                    level='warning',
                                    phase='analyzing',
                                )
                    else:
                        print(
                            f"  🔹 Worker {worker_id}: ⏭️  {package_name} "
                            f"- Not RF (confidence: {confidence:.2f})"
                        )
                        record_skip(package_name, 'not_rf')

                    package_queue.task_done()

                except Exception as e:
                    print(
                        f"  ⚠️  Worker {worker_id}: "
                        f"Error analyzing {package_name}: {e}"
                    )
                    with count_lock:
                        error_count[0] += 1
                    record_skip(package_name, 'error')
                    tracker.log(
                        f'Error analyzing {package_name}: {e}',
                        level='error',
                        phase='analyzing',
                    )
                    package_queue.task_done()

        package_queue = Queue()
        for package_name in potential_packages:
            package_queue.put(package_name)

        print(
            f"Starting {num_workers} parallel analysis workers "
            f"(based on {os.cpu_count() or 4} CPU cores)...\n"
        )
        tracker.update_counts(workers=num_workers)

        workers = []
        for worker_id in range(1, num_workers + 1):
            worker = Thread(
                target=analyze_package_worker,
                args=(package_queue, worker_id),
            )
            worker.start()
            workers.append(worker)

        package_queue.join()
        for worker in workers:
            worker.join()

        final_detected = detected_count[0]
        final_skipped = skipped_count[0]
        final_processed = processed_count[0]
        final_errors = error_count[0]
        # Stable order for admin UI
        final_skipped_packages = sorted(
            skipped_packages,
            key=lambda item: (item.get('reason') or '', item.get('name') or ''),
        )

        tracker.update_counts(
            packages_processed=final_processed,
            packages_detected=final_detected,
            packages_skipped=final_skipped,
            skipped_packages=final_skipped_packages,
        )
        tracker.log(
            f'Analysis complete: {final_detected} detected, '
            f'{final_skipped} skipped, {final_errors} fetch/save errors',
            phase='analyzing',
        )

        download_retries = len(failed_downloads)
        download_retries_succeeded = 0
        download_retries_failed = 0

        if failed_downloads:
            tracker.set_phase(
                'retry_downloads',
                f'Retrying download stats for {len(failed_downloads)} packages',
            )
            print("\n" + "=" * 60)
            print(
                f"Step 3: Retrying download stats for "
                f"{len(failed_downloads)} packages..."
            )
            print("-" * 60)
            print("Using 4 workers with slower rate to avoid API limits...\n")

            def retry_downloads_round(
                packages_to_retry: list, round_num: int, delay: float = 2.0
            ) -> list:
                if not packages_to_retry:
                    return []

                tracker.log(
                    f'Retry round {round_num}: {len(packages_to_retry)} packages '
                    f'(delay {delay}s)',
                    phase='retry_downloads',
                )

                retry_scanner = PyPIScanner(rate_limit_delay=delay)
                retry_queue = Queue()
                for pkg_name in packages_to_retry:
                    retry_queue.put(pkg_name)

                retry_workers = []
                retry_success = [0]
                still_failed = []
                retry_lock = Lock()

                def retry_downloads_worker(worker_id: int):
                    while True:
                        try:
                            pkg_name = retry_queue.get(timeout=5)
                        except Exception:
                            break

                        try:
                            print(
                                f"  🔄 Round {round_num} - Worker {worker_id}: "
                                f"Retrying downloads for {pkg_name}..."
                            )
                            download_stats = retry_scanner._get_download_stats(
                                pkg_name, retry_on_rate_limit=True
                            )

                            if download_stats:
                                update_storage = Storage()
                                patch = {
                                    k: v
                                    for k, v in {
                                        'downloads_total': download_stats.get('overall'),
                                        'downloads_last_month': download_stats.get(
                                            'last_month'
                                        ),
                                        'downloads_last_week': download_stats.get(
                                            'last_week'
                                        ),
                                    }.items()
                                    if v is not None
                                }
                                if patch:
                                    update_storage.update_library(pkg_name, patch)

                                with retry_lock:
                                    retry_success[0] += 1
                                print(
                                    f"  ✅ Round {round_num} - Worker {worker_id}: "
                                    f"Updated downloads for {pkg_name}"
                                )
                            else:
                                print(
                                    f"  ⚠️  Round {round_num} - Worker {worker_id}: "
                                    f"No download data for {pkg_name}"
                                )
                                with retry_lock:
                                    still_failed.append(pkg_name)

                            retry_queue.task_done()
                            time.sleep(delay)

                        except requests.exceptions.HTTPError as e:
                            if "429" in str(e):
                                print(
                                    f"  ⚠️  Round {round_num} - Worker {worker_id}: "
                                    f"Still rate limited for {pkg_name}"
                                )
                                with retry_lock:
                                    still_failed.append(pkg_name)
                                retry_queue.task_done()
                                time.sleep(delay * 2)
                            else:
                                print(
                                    f"  ⚠️  Round {round_num} - Worker {worker_id}: "
                                    f"Error for {pkg_name}: {e}"
                                )
                                with retry_lock:
                                    still_failed.append(pkg_name)
                                retry_queue.task_done()
                        except Exception as e:
                            print(
                                f"  ⚠️  Round {round_num} - Worker {worker_id}: "
                                f"Error for {pkg_name}: {e}"
                            )
                            with retry_lock:
                                still_failed.append(pkg_name)
                            retry_queue.task_done()

                for worker_id in range(1, 5):
                    worker = Thread(
                        target=retry_downloads_worker, args=(worker_id,)
                    )
                    worker.start()
                    retry_workers.append(worker)

                retry_queue.join()
                for worker in retry_workers:
                    worker.join()

                print(
                    f"\n✅ Round {round_num} complete: Successfully fetched "
                    f"downloads for {retry_success[0]}/{len(packages_to_retry)} "
                    f"packages"
                )
                tracker.log(
                    f'Retry round {round_num} complete: '
                    f'{retry_success[0]}/{len(packages_to_retry)} succeeded, '
                    f'{len(still_failed)} still failing',
                    level='warning' if still_failed else 'info',
                    phase='retry_downloads',
                )
                if still_failed:
                    print(f"   ⚠️  {len(still_failed)} packages still need retry")

                return still_failed

            remaining_failed = retry_downloads_round(
                failed_downloads, round_num=1, delay=2.0
            )

            if remaining_failed:
                print("\n" + "-" * 60)
                print(
                    f"Step 4: Second retry round for "
                    f"{len(remaining_failed)} packages..."
                )
                print("Using slower rate (4 second delay) to avoid rate limits...\n")
                time.sleep(10)

                remaining_failed = retry_downloads_round(
                    remaining_failed, round_num=2, delay=4.0
                )

                if remaining_failed:
                    sample = ', '.join(remaining_failed[:10])
                    print(
                        f"\n⚠️  Final: {len(remaining_failed)} packages "
                        f"still failed after 2 retry rounds"
                    )
                    print(f"   These packages may need manual retry later: {sample}")
                    if len(remaining_failed) > 10:
                        print(
                            f"   ... and {len(remaining_failed) - 10} more"
                        )
                    tracker.log(
                        f'{len(remaining_failed)} packages still missing '
                        f'download stats after retries. Sample: {sample}',
                        level='warning',
                        phase='retry_downloads',
                    )

            download_retries_failed = len(remaining_failed)
            download_retries_succeeded = max(
                0, download_retries - download_retries_failed
            )
            tracker.update_counts(
                download_retries=download_retries,
                download_retries_succeeded=download_retries_succeeded,
                download_retries_failed=download_retries_failed,
            )

        tracker.set_phase('finalizing', 'Summarizing crawl run')
        if write_debug and debug_file:
            try:
                with open(debug_file, 'w', encoding='utf-8') as f:
                    json.dump(
                        {
                            'metadata': {
                                'crawl_run_id': run_id,
                                'crawl_date': datetime.now().isoformat(),
                                'total_packages_analyzed': len(potential_packages),
                                'rf_libraries_detected': final_detected,
                                'skipped': final_skipped,
                                'failed_downloads_retried': download_retries,
                            },
                            'packages': debug_data,
                        },
                        f,
                        indent=2,
                        ensure_ascii=False,
                    )
                print(f"\n📄 Debug data saved to: {debug_file}")
                tracker.update_counts(debug_file=debug_file)
                tracker.log(f'Debug data saved to {debug_file}', phase='finalizing')
            except Exception as e:
                print(f"\n⚠️  Could not save debug file: {e}")
                tracker.log(
                    f'Could not save debug file: {e}',
                    level='warning',
                    phase='finalizing',
                )
        else:
            tracker.log('Debug file writing disabled (CRAWL_WRITE_DEBUG off)', phase='finalizing')

        library_count_after = storage.get_library_count()
        summary = {
            'packages_discovered': len(potential_packages),
            'packages_processed': final_processed,
            'packages_detected': final_detected,
            'packages_skipped': final_skipped,
            'skipped_packages': final_skipped_packages,
            'analysis_errors': final_errors,
            'download_retries': download_retries,
            'download_retries_succeeded': download_retries_succeeded,
            'download_retries_failed': download_retries_failed,
            'workers': num_workers,
            'library_count_before': storage.get_crawl_run(run_id).get(
                'library_count_before'
            ),
            'library_count_after': library_count_after,
            'debug_file': debug_file,
        }

        storage.finish_crawl_run(
            run_id,
            status='completed',
            packages_discovered=len(potential_packages),
            packages_processed=final_processed,
            packages_detected=final_detected,
            packages_skipped=final_skipped,
            skipped_packages=final_skipped_packages,
            download_retries=download_retries,
            download_retries_succeeded=download_retries_succeeded,
            download_retries_failed=download_retries_failed,
            library_count_after=library_count_after,
            debug_file=debug_file,
            summary_json=summary,
        )

        print("\n" + "=" * 60)
        print("Crawling complete!")
        print(f"  Crawl run: #{run_id}")
        print(f"  Total packages analyzed: {len(potential_packages)}")
        print(f"  RF libraries detected: {final_detected}")
        print(f"  Skipped/Not RF: {final_skipped}")
        print(f"  Total libraries in database: {library_count_after}")
        print("=" * 60)

    except Exception as exc:
        print(f"\n❌ Crawl failed: {exc}")
        storage.finish_crawl_run(
            run_id,
            status='failed',
            error_message=str(exc),
            library_count_after=storage.get_library_count(),
        )
        raise


if __name__ == "__main__":
    main()
