from django.db import migrations, models


class Migration(migrations.Migration):
    """Allow duplicate strain names, matching Media.

    Strain IDs, rather than names, are the unique identifiers.
    """

    dependencies = [
        ('registry', '0033_sample_strain_many_to_many'),
    ]

    operations = [
        migrations.AlterField(
            model_name='strain',
            name='name',
            field=models.CharField(max_length=100),
        ),
    ]
