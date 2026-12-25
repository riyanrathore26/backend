import requests
import boto3
import os
from io import BytesIO
from PIL import Image, ImageFile, ImageOps
# Increase PIL image size limit to prevent decompression bomb error
Image.MAX_IMAGE_PIXELS = None  # Removes the limit entirely
ImageFile.LOAD_TRUNCATED_IMAGES = True  # Help handle problematic images
import tempfile
from datetime import datetime
import json
import uuid


def lambda_handler(event, context):
    print("started execution and updated via cli updating again,update again update again")
    # setup api_keys, bucket_name, session etc. 
    # original in image_processor.py
    designs_bucket = os.environ['DESIGNS_BUCKET']
    profiles_bucket = os.environ['PROFILES_BUCKET']
    bucket_name = designs_bucket
    models_bucket = os.environ['MODELS_BUCKET']

    try:
        aws_access_key_id = os.environ['taklu_chabi']
        aws_secret_access_key = os.environ['gupto_chabi']
    except KeyError as e:
        print(f"Environment variable {e} not set.")
        return {
            'statusCode': 500,
            'body': json.dumps('Internal Server Error')
        }
    
    session = boto3.Session(
        aws_access_key_id= aws_access_key_id,
        aws_secret_access_key= aws_secret_access_key,
        region_name='ap-south-1'
    )
    s3_client = session.client(
        "s3",
        region_name="ap-south-1",
        config=boto3.session.Config(signature_version="s3v4")
        )

    dynamodb = boto3.resource('dynamodb', region_name='ap-south-1')
    table = dynamodb.Table(os.environ['designs_table'])
    table2 = dynamodb.Table(os.environ['actions_table'])
    table3 = dynamodb.Table(os.environ['user_abuse_table'])

    S3_key = ''
    s3_url = ''
    
    # ---------------------- START ---------------------- #

    user_id = event.get('user_id', 'anonymous')    # to be changed to event['user_id']

    if user_id == 'anonymous':
        user_id = user_id + '-' + str(int(datetime.now().timestamp())) + '-' + str(uuid.uuid4())
        print("user_id generated: ", user_id)
    else :
        """
        # validate user_id against cognito
        user_id_check_result = user_id_check(user_id)
        print("user_id_check_result: ", user_id_check_result)
        if user_id_check_result['valid'] == False:
            # update user_abuse_table
            table3.put_item(
                Item={
                    'user_id': user_id,
                    'timestamp': str(datetime.now()),
                    'abuse_type': user_id_check_result,
                    'event': event
                }
            )
            return {
                    'statusCode': 400,
                    'body': json.dumps('Invalid user_id')
                    }
        """

    uuid_val = event.get('design_uuid_val', None)
    description = event.get('description', None)
    operation = event.get('operation', None)
    fileName = event.get('fileName',None)
    fileType = event.get('fileType','image/png')
    date_time = str(datetime.now())
    print("fileType",fileType)

    content_type = event.get('content_type', 'design')
    if content_type == 'profile':
        bucket_name = profiles_bucket
    elif content_type == 'model':
        bucket_name = models_bucket
    else:
        bucket_name = designs_bucket
    
     # s3_url = upload_image_to_s3(session, bucket_name, uuid_val, image_to_be_uploaded, 'image/png')
    
    if operation == 'upload':
        # uuid_val = uuid_val + '-' + 'uploaded'

        # generate pre-signed URL for s3
        try:
            response = presigned_url_generator(session, bucket_name,
                                               uuid_val, fileType)

        except Exception as e:
            print("Error generating pre-signed URL:", e)
            return {
                'statusCode': 400,
                'body': json.dumps('Error generating pre-signed URL')
            }
        
        # get the url from response and store in s3_url
        s3_url = response

        # Save the design in designs_table and actions_table   
        try: 
                table.put_item(
                    Item={
                        'user_id': user_id,
                        'uuid_val': uuid_val,
                        'design_generate_time': date_time,
                        'type': 'uploaded',
                        'uuid_val': uuid_val,
                        'description': description,
                        'design_key': uuid_val,
                        'design_url': s3_url,
                        'timestamp': int(datetime.now().timestamp() * 1000)
                    }
                )

        except Exception as e:
                print("Error updating designs table:", e)
                return {
                    'statusCode': 400,
                    'body': json.dumps('Error saving design')
                }

            
        # update actions table: getItem row for user_id from actions table. if row exists, update the row with new design_url. if row does not exist, create a new row with new design_url
        try:
                table2.put_item(
                    Item={
                        'user_id': user_id,
                        'uuid_val': uuid_val,
                        'action_time': date_time,
                        'action_type': 'design_uploaded',
                        'uuid_val': uuid_val,
                        'description': description,
                        'design_key': uuid_val,
                        'design_url': s3_url,
                        'timestamp': int(datetime.now().timestamp() * 1000)
                    }
                )
            
        except Exception as e:
                print("Error updating actions table:", e)
                return {
                    'statusCode': 400,
                    'body': json.dumps('Error saving action')
                }
        
        return {
            'statusCode': 200,
            'body': json.dumps({
                's3_url': s3_url
            }
        )
        }
    
    elif operation == 'download':
        # generate pre-signed URL for s3 for GET
        resized_s3_url = ''
        resized_s3_key = ''
        s3_url = ''
        
        try:
            # uuid_val = uuid_val + '-' + 'uploaded' 
            s3_key = uuid_val
            print("s3_key: ", s3_key)

            # Get image dimensions
            width, height = get_width_height_from_s3(s3_client, bucket_name, s3_key)
            print("width: ", width, "height: ", height)
            # update designs table with dimensions
            table.update_item(
                Key={'user_id': user_id, 'uuid_val': uuid_val},
                UpdateExpression='SET width = :width, height = :height',
                ExpressionAttributeValues={':width': width, ':height': height}
            )

            # Generate pre-signed URL
            s3_url = generate_s3_url(s3_client, bucket_name, s3_key)
            print("presinedurl",s3_url)

            # check if width or height is greater than 1024
            if width > 1024 or height > 1024:
                # check if resized image is already saved in designs table
                response = table.get_item(Key={'user_id': user_id, 'uuid_val': uuid_val + '-resized'})
                
                if 'Item' in response:
                    print("response for resized image: ", response['item'])
                    item = response['Item']
                    resized_s3_key = item.get('resized_s3_key', None)
                    resized_s3_url = item.get('resized_s3_url', None)
                else:
                    print("resized image not found, resizing...")
                    resized_s3_key = uuid_val + '-resized'
                    resized_s3_url = resize_image(s3_client, bucket_name, s3_key, resized_s3_key, session)
                    # update designs table with resized image
                    table.update_item(
                        Key={'user_id': user_id, 'uuid_val': uuid_val + '-resized'},
                        UpdateExpression='SET resized_s3_key = :resized_s3_key, resized_s3_url = :resized_s3_url',
                        ExpressionAttributeValues={':resized_s3_key': resized_s3_key, ':resized_s3_url': resized_s3_url}
                    )

        except Exception as e:
            print("Error generating pre-signed URL:", e)
            return {
                'statusCode': 400,
                'body': json.dumps('Error generating pre-signed URL')
            }

        return {
            'statusCode': 200,
            'body': json.dumps({
                's3_url': s3_url,
                # 'resized_s3_url': resized_s3_url,
                's3_key': s3_key,
                # 'resized_s3_key': resized_s3_key,
                'dimensions': {
                    'width': int(width) if width is not None else None,
                    'height': int(height) if height is not None else None
                }
            }
        )
        }

    elif operation == 'download_model':
        try:
            model_s3_key = event.get('model_s3_key', None)
            model_resized_s3_key = event.get('model_resized_s3_key', None)
            if model_s3_key:
                model_s3_url = generate_s3_url(s3_client, bucket_name, model_s3_key)
                if model_resized_s3_key:
                    model_resized_s3_url = generate_s3_url(s3_client, bucket_name, model_resized_s3_key)
                else:
                    model_resized_s3_url = model_s3_url
            else:
                return {
                    'statusCode': 400,
                    'body': json.dumps('Model S3 key not found')
                }
        except Exception as e:
            print("Error generating pre-signed URL:", e)
            return {
                'statusCode': 400,
                'body': json.dumps('Error generating pre-signed URL')
            }
        return {
            'statusCode': 200,
            'body': json.dumps({
                'model_s3_url': model_s3_url,
                'model_resized_s3_url': model_resized_s3_url,
                'model_s3_key': model_s3_key,
                'model_resized_s3_key': model_resized_s3_key
            }
        )
        }
    
    elif operation == 'resize':
        # resize the image to 1024 width keeping the aspect ratio and save it to s3 with new key    
        try:
            s3_key = uuid_val
            # create a new key for the resized image
            resized_s3_key = uuid_val + '-resized'
            # resize the image
            resized_s3_url = resize_image(s3_client, bucket_name, s3_key, resized_s3_key, session)
        except Exception as e:
            print("Error resizing image:", e)
            return {
                'statusCode': 400,
                'body': json.dumps('Error resizing image')
            }
        return {
            'statusCode': 200,
            'body': json.dumps({
                's3_url': resized_s3_url,
                'resized_s3_key': resized_s3_key
            }
        )
        }

# ---------------------- Support Functions ---------------------- #

def presigned_url_generator(session, bucket_name, key, content_type= 'image/png'):
    print ("session: ", session)
    s3_client = session.client('s3', region_name='ap-south-1', endpoint_url='https://s3.ap-south-1.amazonaws.com')
    try:
        s3_url = s3_client.generate_presigned_url('put_object',
                                                    Params={'Bucket': bucket_name,
                                                            'Key': key,
                                                            'ContentType': content_type},
                                                    ExpiresIn=24000) # 6 hours
    except Exception as e:
        print("Error generating pre-signed URL:", e)
        return None
    return s3_url

def generate_s3_url(s3_client, bucket_name, s3_key):
    s3_url = s3_client.generate_presigned_url('get_object',
                                                Params={'Bucket': bucket_name,
                                                        'Key': s3_key},
                                                ExpiresIn=24000) # 6 hours
    return s3_url

def download_image(image_url):
    response = requests.get(image_url)
    if response.status_code != 200:
        return None
    return BytesIO(response.content)


"""
def upload_image_to_s3(session, bucket_name, image_key, image_data, image_content_type):
    s3 = session.resource('s3', region_name='ap-south-1')
    s3.Bucket(bucket_name).put_object(Key=image_key, Body=image_data, ContentType=image_content_type)

    s3_client = session.client('s3', region_name='ap-south-1')
    s3_url = s3_client.generate_presigned_url('get_object',
                                              Params={'Bucket': bucket_name, 
                                                      'Key': image_key},
                                              ExpiresIn=24000) # 10 hours
    return s3_url
"""

def upload_image_to_s3(session, bucket_name, image_key, image_data, content_type):
    s3 = session.client('s3', region_name='ap-south-1', endpoint_url='https://s3.ap-south-1.amazonaws.com')

    s3.put_object(
        Bucket=bucket_name,
        Key=image_key,
        Body=image_data,
        ContentType=content_type,
        CacheControl="no-cache"
    )

    url = s3.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": bucket_name,
            "Key": image_key,
            "ResponseCacheControl": "no-cache"
        },
        ExpiresIn=24000
    )

    return url

def user_id_check(user_id):
    # Initialize Cognito Identity Provider client
    client = boto3.client('cognito-idp')
    user_pool_id = os.environ.get('COGNITO_USER_POOL_ID')  # Get user pool ID from environment variables

    try:
        # Attempt to get the user from Cognito User Pool
        response = client.admin_get_user(
            UserPoolId=user_pool_id,
            Username=user_id
            )
        
        # User found, process response as needed
        print("User found:", response)
        return {"valid": True, "user_data": response}

    except client.exceptions.UserNotFoundException:
        # User not found in Cognito User Pool
        print("User not found")
        return {"valid": False, "message": "User not found"}

    except Exception as e:
        # Handle other potential errors
        print("Error:", str(e))
        return {"valid": False, "message": str(e)}
    

def get_width_height_from_s3(s3_client, bucket_name, S3_key):
    try:
        # download the image from S3
        image_file = tempfile.NamedTemporaryFile(delete=False)
        s3_client.download_file(bucket_name, S3_key, image_file.name)

        # open the image file using PIL
        img = Image.open(image_file.name)
        img = ImageOps.exif_transpose(img)  # applies rotation from EXIF

        # width, height = img.size
        width = img.width
        height = img.height
        print("width: ", width, "height: ", height)
        return width, height
    except Exception as e:
        print("Error getting image dimensions: ", str(e))
        return None, None
    finally:
        # close the image file
        image_file.close()
        os.unlink(image_file.name)

def resize_image(s3_client, bucket_name, s3_key, new_key, session):
    print("resizing image with key: ", s3_key, "to new key: ", new_key, "in bucket: ", bucket_name)
    # download the image from S3
    try:
        image_file = tempfile.NamedTemporaryFile(delete=False)
        s3_client.download_file(bucket_name, s3_key, image_file.name)
    except s3_client.exceptions.ClientError as e:
        if e.response['Error']['Code'] == '404':
            print(f"Error: Image not found in S3 bucket {bucket_name} with key {s3_key}")
            raise Exception(f"Image not found in S3 bucket {bucket_name} with key {s3_key}")
        else:
            print(f"Error downloading image from S3: {str(e)}")
            raise e
    print("image downloaded to: ", image_file.name)

    try:
        # Ensure PIL's decompression bomb protection is disabled for this operation
        original_max_pixels = Image.MAX_IMAGE_PIXELS
        Image.MAX_IMAGE_PIXELS = None
        
        # open the image file using PIL
        img = Image.open(image_file.name)
        img = ImageOps.exif_transpose(img)  # applies rotation from EXIF
        print("image opened")
        # width, height = img.size
        width = img.width
        height = img.height
        print("width: ", width, "height: ", height)
        print(f"Original image dimensions: {width}x{height} ({width*height} pixels)")
        
        # If image is very large, consider downsampling more aggressively
        aspect_ratio = width / height
        new_width = min(width, 1024)  # Limit to 1024 width
        new_height = int(new_width / aspect_ratio)
        
        img = img.resize((new_width, new_height), Image.LANCZOS)
        print(f"Image resized to: {new_width}x{new_height}")
        
        # Save to a temporary file first to avoid memory issues with large images
        temp_output = tempfile.NamedTemporaryFile(delete=False, suffix='.png')
        img.save(temp_output.name, format='PNG')
        temp_output.close()
        
        # Upload the temp file to S3
        with open(temp_output.name, 'rb') as f:
            new_s3_url = upload_image_to_s3(session, bucket_name, new_key, f.read(), 'image/png')
        
        # Clean up
        os.unlink(temp_output.name)
        print("image uploaded to: ", new_s3_url)
        
        # Restore original setting
        Image.MAX_IMAGE_PIXELS = original_max_pixels
        
        return new_s3_url
        
    except Exception as e:
        print(f"Error processing image: {str(e)}")
        raise e
    finally:
        # close and delete the temporary file
        image_file.close()
        if os.path.exists(image_file.name):
            os.unlink(image_file.name)