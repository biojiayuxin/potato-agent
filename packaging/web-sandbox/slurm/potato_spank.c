/* Required on every compute node that accepts jobs from Potato accounts. */
#define _POSIX_C_SOURCE 200809L
#include <pwd.h>
#include <slurm/spank.h>
#include <stdlib.h>
#include <string.h>
#include <sys/apparmor.h>
#include <sys/prctl.h>
#include <unistd.h>

SPANK_PLUGIN(potato_web_task, 1);

#define PROFILE "potato-web-task"

/* Slurm calls this in each remote task after dropping privileges and before
 * starting user code. A submitter can replace the entire job environment.
 * Only use Slurm's job UID and the compute node's account database. */
int slurm_spank_task_init(spank_t sp, int argc, char **argv)
{
    uid_t uid;
    struct passwd entry, *user = NULL;
    char buf[16384], *label = NULL, *mode = NULL;

    if (spank_get_item(sp, S_JOB_UID, &uid) != ESPANK_SUCCESS ||
        uid != getuid() || uid != geteuid() ||
        getpwuid_r(uid, &entry, buf, sizeof(buf), &user) != 0 || !user) {
        slurm_error("Potato: cannot verify Slurm task identity");
        return -1;
    }

    /* Site admins can include additional bound Linux logins in plugstack.conf. */
    int managed = strncmp(user->pw_name, "hmx_", 4) == 0;
    for (int i = 0; i < argc && !managed; i++)
        managed = strcmp(user->pw_name, argv[i]) == 0;
    if (!managed)
        return 0;

    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) ||
        aa_change_profile(PROFILE) || aa_getcon(&label, &mode) < 0 ||
        !label || strcmp(label, PROFILE) || !mode || strcmp(mode, "enforce")) {
        free(label);
        slurm_error("Potato: cannot enforce the web task profile");
        return -1;
    }
    free(label);
    return 0;
}
