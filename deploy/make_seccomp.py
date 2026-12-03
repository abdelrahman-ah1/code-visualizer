"""Writes deploy/seccomp.json, the system calls the app's containers may make: Docker's default allowlist (moby's
profiles/seccomp/default.json, 2025), narrowed where this server needs less, plus exactly what bubblewrap and gdb need
inside a container that has no capabilities.

    python3 deploy/make_seccomp.py          # after changing this file; backend/tests/test_deploy.py checks they match

Docker's default profile allows clone and unshare with namespace flags, mount, umount2, pivot_root and sethostname only
to a container with CAP_SYS_ADMIN. This one allows them to a container with no capabilities at all, which bubblewrap
needs to build each run's namespaces and file system view, and refuses modify_ldt, 32-bit and x32 calls. Each run is
then shut in by bubblewrap as well (sandbox.py), which also stops it from making namespaces of its own."""
import json
from pathlib import Path
import sys

BASE = """accept accept4 access adjtimex alarm bind brk cachestat capget capset chdir chmod chown chown32 clock_adjtime
clock_adjtime64 clock_getres clock_getres_time64 clock_gettime clock_gettime64 clock_nanosleep clock_nanosleep_time64
close close_range connect copy_file_range creat dup dup2 dup3 epoll_create epoll_create1 epoll_ctl epoll_ctl_old
epoll_pwait epoll_pwait2 epoll_wait epoll_wait_old eventfd eventfd2 execve execveat exit exit_group faccessat faccessat2
fadvise64 fadvise64_64 fallocate fanotify_mark fchdir fchmod fchmodat fchmodat2 fchown fchown32 fchownat fcntl fcntl64
fdatasync fgetxattr flistxattr flock fork fremovexattr fsetxattr fstat fstat64 fstatat64 fstatfs fstatfs64 fsync
ftruncate ftruncate64 futex futex_requeue futex_time64 futex_wait futex_waitv futex_wake futimesat getcpu getcwd
getdents getdents64 getegid getegid32 geteuid geteuid32 getgid getgid32 getgroups getgroups32 getitimer getpeername
getpgid getpgrp getpid getppid getpriority getrandom getresgid getresgid32 getresuid getresuid32 getrlimit
get_robust_list getrusage getsid getsockname getsockopt get_thread_area gettid gettimeofday getuid getuid32 getxattr
getxattrat inotify_add_watch inotify_init inotify_init1 inotify_rm_watch io_cancel ioctl io_destroy io_getevents
io_pgetevents io_pgetevents_time64 ioprio_get ioprio_set io_setup io_submit ipc kill landlock_add_rule
landlock_create_ruleset landlock_restrict_self lchown lchown32 lgetxattr link linkat listen listmount listxattr
listxattrat llistxattr _llseek lremovexattr lseek lsetxattr lstat lstat64 madvise map_shadow_stack membarrier
memfd_create memfd_secret mincore mkdir mkdirat mknod mknodat mlock mlock2 mlockall mmap mmap2 mprotect mq_getsetattr
mq_notify mq_open mq_timedreceive mq_timedreceive_time64 mq_timedsend mq_timedsend_time64 mq_unlink mremap mseal msgctl
msgget msgrcv msgsnd msync munlock munlockall munmap name_to_handle_at nanosleep newfstatat _newselect open openat
openat2 pause pidfd_open pidfd_send_signal pipe pipe2 pkey_alloc pkey_free pkey_mprotect poll ppoll ppoll_time64 prctl
pread64 preadv preadv2 prlimit64 process_mrelease pselect6 pselect6_time64 pwrite64 pwritev pwritev2 read readahead
readlink readlinkat readv recv recvfrom recvmmsg recvmmsg_time64 recvmsg remap_file_pages removexattr removexattrat
rename renameat renameat2 restart_syscall rmdir rseq rt_sigaction rt_sigpending rt_sigprocmask rt_sigqueueinfo
rt_sigreturn rt_sigsuspend rt_sigtimedwait rt_sigtimedwait_time64 rt_tgsigqueueinfo sched_getaffinity sched_getattr
sched_getparam sched_get_priority_max sched_get_priority_min sched_getscheduler sched_rr_get_interval
sched_rr_get_interval_time64 sched_setaffinity sched_setattr sched_setparam sched_setscheduler sched_yield seccomp
select semctl semget semop semtimedop semtimedop_time64 send sendfile sendfile64 sendmmsg sendmsg sendto setfsgid
setfsgid32 setfsuid setfsuid32 setgid setgid32 setgroups setgroups32 setitimer setpgid setpriority setregid setregid32
setresgid setresgid32 setresuid setresuid32 setreuid setreuid32 setrlimit set_robust_list setsid setsockopt
set_thread_area set_tid_address setuid setuid32 setxattr setxattrat shmat shmctl shmdt shmget shutdown sigaltstack
signalfd signalfd4 sigprocmask sigreturn socketcall socketpair splice stat stat64 statfs statfs64 statmount statx
symlink symlinkat sync sync_file_range syncfs sysinfo tee tgkill time timer_create timer_delete timer_getoverrun
timer_gettime timer_gettime64 timer_settime timer_settime64 timerfd_create timerfd_gettime timerfd_gettime64
timerfd_settime timerfd_settime64 times tkill truncate truncate64 ugetrlimit umask uname unlink unlinkat uretprobe utime
utimensat utimensat_time64 utimes vfork vmsplice wait4 waitid waitpid write writev""".split()

profile = {
    "comment": "Code Visualizer: Docker's default seccomp allowlist, plus what bubblewrap needs to build each run's sandbox "
               "inside a container without capabilities (clone with namespace flags, unshare, mount, umount2, "
               "pivot_root, sethostname) and the personality value gdb uses to turn off address randomization. "
               "64-bit system calls only (x86-64 and arm64): 32-bit and x32 calls are refused. See deploy/README.md.",
    "defaultAction": "SCMP_ACT_ERRNO",
    "defaultErrnoRet": 1,
    "archMap": [
        {"architecture": "SCMP_ARCH_X86_64", "subArchitectures": []},
        {"architecture": "SCMP_ARCH_AARCH64", "subArchitectures": []},
    ],
    "syscalls": [
        {"names": BASE, "action": "SCMP_ACT_ALLOW",
         "comment": "Docker's default list of always-allowed system calls"},
        {"names": ["ptrace", "process_vm_readv", "process_vm_writev"], "action": "SCMP_ACT_ALLOW",
         "comment": "gdb records every C++ run; LeakSanitizer stops the program's threads with ptrace (Docker allows these on kernels 4.8 and later)"},
        {"names": ["socket"], "action": "SCMP_ACT_ALLOW", "args": [{"index": 0, "value": 40, "op": "SCMP_CMP_NE"}],
         "comment": "every socket family but AF_VSOCK, as Docker's default"},
        *({"names": ["personality"], "action": "SCMP_ACT_ALLOW", "args": [{"index": 0, "value": v, "op": "SCMP_CMP_EQ"}],
           "comment": c} for v, c in [(0, "PER_LINUX, as Docker's default"), (8, "PER_LINUX32, as Docker's default"),
                                      (131072, "UNAME26, as Docker's default"), (131080, "UNAME26 | PER_LINUX32, as Docker's default"),
                                      (4294967295, "query the current value, as Docker's default"),
                                      (262144, "ADDR_NO_RANDOMIZE: gdb starts each program without address randomization")]),
        {"names": ["arch_prctl"], "action": "SCMP_ACT_ALLOW", "includes": {"arches": ["amd64"]}},
        {"names": ["sync_file_range2"], "action": "SCMP_ACT_ALLOW", "includes": {"arches": ["arm64"]}},
        {"names": ["clone", "unshare"], "action": "SCMP_ACT_ALLOW",
         "comment": "bubblewrap makes each run's namespaces (user, mount, pid, network, ipc, uts, cgroup). Docker allows "
                    "namespace flags only with CAP_SYS_ADMIN, which this container does not have; the run itself cannot "
                    "make more (bwrap --disable-userns)"},
        {"names": ["mount", "umount2", "pivot_root", "sethostname"], "action": "SCMP_ACT_ALLOW",
         "comment": "bubblewrap builds each run's file system view and names its host, inside the run's own namespaces"},
        {"names": ["clone3"], "action": "SCMP_ACT_ERRNO", "errnoRet": 38,
         "comment": "ENOSYS, as Docker's default: seccomp cannot read clone3's flags, and the C library falls back to clone"},
    ],
}


def text():
    return json.dumps(profile, indent=2) + "\n"


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("seccomp.json")
    target.write_text(text())
    print(f"wrote {target}: {len(BASE)} always-allowed calls plus {len(profile['syscalls']) - 1} rules")
