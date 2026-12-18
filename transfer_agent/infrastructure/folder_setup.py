"""Port of FolderSetup.cs."""
from __future__ import annotations

from transfer_agent.data.schema.schema_migrator import SchemaMigrator
from transfer_agent.data.repositories.status_folder_repository import StatusFolderRepository
from transfer_agent.mail.imail_gateway import IMailGateway


class FolderSetup:
    @staticmethod
    def run(mail: IMailGateway, schema: SchemaMigrator, repo: StatusFolderRepository) -> bool:
        """Creates every folder listed in status_folders that the mailbox does not have yet. Safe to run repeatedly."""
        schema.apply()
        wanted = repo.get_all()
        mail.connect()

        before = {f.lower() for f in mail.list_folders()}
        mail.ensure_folders([f.folder_path for f in wanted])
        after = {f.lower() for f in mail.list_folders()}

        for f in wanted:
            key = f.folder_path.lower()
            state = ("exists " if key in before else "created") if key in after else "MISSING"
            print(f"{state}  {f.folder_path}")

        missing = sum(1 for f in wanted if f.folder_path.lower() not in after)
        created = sum(1 for f in wanted if f.folder_path.lower() not in before and f.folder_path.lower() in after)
        print(f"{len(wanted)} folders in status_folders: {created} created, {len(wanted) - created - missing} already existed, {missing} missing")
        return missing == 0


run = FolderSetup.run
