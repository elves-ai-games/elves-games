// Installed only for the first, operator-authorized Jenkins restart.
import hudson.model.FreeStyleProject
import hudson.model.Item
import hudson.model.User
import hudson.security.AuthorizationMatrixProperty
import hudson.security.HudsonPrivateSecurityRealm
import hudson.security.ProjectMatrixAuthorizationStrategy
import jenkins.model.Jenkins
import jenkins.security.ApiTokenProperty
import org.jenkinsci.plugins.matrixauth.AuthorizationType
import org.jenkinsci.plugins.matrixauth.PermissionEntry
import java.nio.file.Files
import java.nio.file.LinkOption

def server = Jenkins.get()
def realm = server.securityRealm
def matrix = server.authorizationStrategy
assert realm instanceof HudsonPrivateSecurityRealm
assert matrix instanceof ProjectMatrixAuthorizationStrategy

def setup = new File('@ROOT@/setup')
def token = new File(setup, 'trigger-token').toPath()
if (!Files.isRegularFile(token, LinkOption.NOFOLLOW_LINKS) || Files.size(token) != 0L) return
assert Files.isWritable(token)
def jobName = 'elves-games'
def userId = jobName + '-actions'
assert server.getItem(jobName) == null : 'Portal job already exists'
assert User.getById(userId, false) == null : 'Portal account already exists'
def job = new File(setup, 'job.xml').withInputStream { stream ->
    server.createProjectFromXML(jobName, stream)
}
assert job instanceof FreeStyleProject
def account = realm.createAccount(userId, UUID.randomUUID().toString() + UUID.randomUUID().toString())
def principal = new PermissionEntry(AuthorizationType.USER, userId)
def rights = new AuthorizationMatrixProperty(Collections.emptyList())
rights.add(Item.READ, principal)
rights.add(Item.BUILD, principal)
job.addProperty(rights)
job.setAssignedLabel(server.getSelfLabel())
matrix.add(Jenkins.READ, principal)
job.save()
server.save()
def created = account.getProperty(ApiTokenProperty).generateNewToken('Elves Games GitHub Actions')
account.save()
Files.writeString(token, created.plainValue)
println 'Elves Games job configured.'
