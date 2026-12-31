/* What Android lacks for the seed, supplied by the app and read before bootstrap/ck.c. */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>
/* Memory is not shared by name: a region is its process's own, of the same kind of pages. */
#define shm_open(name, flags, mode) ((int)syscall(__NR_memfd_create, name, 1u))
#define shm_unlink(name) ((void)(name), 0)
/* The seed looks for its tree beside its program, but an app's programs lie in a folder that holds
 * nothing else. The app names the tree in CK_HOME, where an empty file `ck` stands for the program. */
static inline ssize_t phone_program(char *to, size_t n) {
  const char *home = getenv("CK_HOME"); int len = home ? snprintf(to, n, "%s/ck", home) : -1;
  return len > 0 && (size_t)len < n ? len : -1;
}
#define readlink(path, to, n) phone_program(to, n)
